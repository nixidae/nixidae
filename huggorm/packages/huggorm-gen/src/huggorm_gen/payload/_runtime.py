"""
Hand-written runtime for generated wrappers. NOT generated.

Two execution strategies:

- AffineRunner: one dedicated thread per wrapper. The target object is
  CONSTRUCTED on that thread and every call hops to it. Use for classes
  whose C++ implementation is not thread-safe.
- PoolRunner: a shared thread pool. Any thread may touch the object.
  Use for thread-safe classes.

Both run each call on a thread they own and name. That thread settles
the call with one :meth:`call_soon_threadsafe`, so the awaiting task wakes
once per call.

Exception policy:

- Typed errors (:class:`WrapperError` subclasses) pass through untouched.
  They are recognized by duck-typing: they carry a to_dict() method,
  which keeps error handling uniform regardless of where the failure came from.
- Anything else is wrapped in InternalError with the original as
  __cause__, so C++ exceptions and programming bugs arrive uniformly.
- Construction failures are cached and re-raised on every call; we do
  not retry a factory that already failed.
"""

from __future__ import annotations

import asyncio
import collections
import concurrent.futures
import contextlib
import copy
import dataclasses
import functools
import importlib
import inspect
import queue
import threading
import types
import weakref
from collections.abc import Awaitable, Callable, Iterable, Iterator
from typing import Any, Protocol, TypeVar, runtime_checkable

import anyio
from anyio.abc import TaskGroup

from ._callspec import Call, Hook, Local, Wire, WireKind

# What a `run` function answers. A TypeVar, not `run[T]`: what ships
# parses on Python 3.11.
T = TypeVar("T")

_POOL: _Pool | None = None
_POOL_LOCK = threading.Lock()
# How many blocking calls may be in flight at once. Four is a default,
# not a law: a store call talks to a daemon or a database and spends
# most of its time waiting, so an application doing bulk work wants
# more, and one embedded beside other thread pools may want fewer.
_POOL_SIZE = 4


def set_pool_size(workers: int) -> None:
    """Size the shared pool, before anything uses it.

    Every pool-threaded call in every generated wrapper runs here, so
    four concurrent blocking store calls saturate the default and the
    fifth waits. A library cannot guess the right number - it depends
    on the application, not on this package - so it takes one.

    Raises once the pool exists. A live pool keeps the size it started
    with, and pretending otherwise would silently keep the old size."""
    global _POOL_SIZE
    if workers < 1:
        raise ValueError(f"pool size must be at least 1, got {workers}")
    with _POOL_LOCK:
        if _POOL is not None:
            raise RuntimeError(
                "the shared pool is already running; set_pool_size must be called before the first pool-threaded call"
            )
        _POOL_SIZE = workers


# What answers the caller's W3C `traceparent`, or None: no tracing, and
# a call pays one check.
_TRACEPARENT: Callable[[], str] | None = None


def set_traceparent_source(source: Callable[[], str] | None) -> Callable[[], str] | None:
    """Name what answers the caller's W3C ``traceparent``, or None to stop. Answers the one before.

    *source* runs on the event loop thread as each call starts, so it
    sees the caller's context: :mod:`opentelemetry` keeps the current span in
    a contextvar. Nix sends the answer with each operation to a daemon
    that names the ``open-telemetry`` feature, and the daemon parents its
    work on it. An empty answer sends nothing to parent on.

    A hook and not a dependency: this package imports no tracing
    library, and the caller that exports spans owns the choice. A caller
    puts back the one it replaced, so a nested caller leaves the outer
    one in place."""
    global _TRACEPARENT
    previous, _TRACEPARENT = _TRACEPARENT, source
    return previous


class WrapperError(Exception):
    """Base for typed, serializable errors raised inside wrapped targets."""

    code = "wrapper_error"

    def __init__(self, message: str = ""):
        super().__init__(message)
        self.message = message

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "message": self.message}

    # No from_dict. Rebuilding an error is a WIRE concern and it lives
    # at the wire, where the emitted `_policy` says which classes
    # exist. This module is emitted beside the wrappers and must not
    # know which library it wraps, so it holds no map of library
    # errors to guess a cause from (nixidae/nixidae#573).


class InternalError(WrapperError):
    """Wrapper for unexpected errors (C++ exceptions, bugs)."""

    code = "internal"

    def __init__(self, message: str, cause: BaseException):
        super().__init__(message)
        self.__cause__ = cause

    def to_dict(self) -> dict[str, str]:
        d = super().to_dict()
        cause = self.__cause__
        d["cause_type"] = type(cause).__name__
        d["cause_message"] = str(cause)
        return d


@runtime_checkable
class TypedError(Protocol):
    """An error the declarations name, which crosses as itself.

    A protocol, not :class:`WrapperError`: the bindings are imported BY this
    runtime and cannot import it back, so a declared Nix error cannot
    subclass it."""

    def to_dict(self) -> dict[str, Any]: ...


def typed_or_internal(label: str, e: Exception) -> Exception:
    """What a failure crosses as: a typed error as itself, anything
    else as an :class:`InternalError` that carries it."""
    if isinstance(e, TypedError):
        return e
    return InternalError(f"{label} failed", cause=e)


def _with_async_parts(e: Exception) -> None:
    """Put each in-process part of a typed error *e* that is a served
    class in its async form, as a call's return is. Not in :func:`typed_or_internal`,
    which a server and a client call to encode a fault.

    By name off :attr:`_local_fields`, which the declaration states and
    the errors module carries: this module must not import the
    library it wraps. Only a pool class adopts here, because a part
    has no producing runner; an affine one refuses in its :meth:`adopt`."""
    classes = _classes().CLASSES
    for name, _ in getattr(e, "_local_fields", ()):
        part = getattr(e, name)
        served = classes.get(type(part).__name__)
        if served is not None and not isinstance(part, served):
            setattr(e, name, served._adopt(part, PoolRunner(None)))


def _typed_failure(label: str, e: Exception) -> Exception:
    """What a failure of a call crosses to its caller as. The caller
    raises it ``from e`` when it is not *e*."""
    failure = typed_or_internal(label, e)
    if failure is e:
        _with_async_parts(e)
    else:
        failure.__cause__ = e
    return failure


@contextlib.contextmanager
def _typed(label: str) -> Iterator[None]:
    """Raise what :func:`typed_or_internal` makes of a failure."""
    try:
        yield
    except Exception as e:
        failure = _typed_failure(label, e)
        if failure is e:
            raise
        raise failure from e


def _shared_pool() -> _Pool:
    global _POOL
    with _POOL_LOCK:
        if _POOL is None:
            _POOL = _Pool(_POOL_SIZE)
        return _POOL


# Nix's evaluator stack: `nix::setStackSize(60 * 1024 * 1024)` in
# `src/nix/main.cc`. Only the CLI's `main()` sets it, so an embedder's thread
# keeps the 8 MiB `RLIMIT_STACK` gives it, and the default `max-call-depth`
# of 10000 needs about 27 MB: `let f = n: f (n + 1); in f 0` segfaults the
# process instead of raising. A pthread stack is mmap'd and no rlimit bounds
# it. nanopynix measured all of this (`_core/_nix_executor.py`).
EVAL_STACK = 60 * 1024 * 1024
# `threading.stack_size` is process-global, so it is held only across the
# one spawn it is for.
_STACK_LOCK = threading.Lock()


def _start_with_eval_stack(thread: threading.Thread) -> None:
    with _STACK_LOCK:
        previous = threading.stack_size(EVAL_STACK)
        try:
            thread.start()
        finally:
            threading.stack_size(previous)


class _Runnable(Protocol):
    """Work a thread of :class:`_Home` or :class:`_Pool` runs. :meth:`run` raises nothing:
    it hands every outcome to whoever waits for it."""

    def run(self) -> None: ...


class _Job:
    """One piece of work and the future it answers."""

    __slots__ = ("_fn", "future")

    def __init__(self, fn: Callable[[], Any]) -> None:
        self._fn = fn
        self.future: concurrent.futures.Future[Any] = concurrent.futures.Future()

    def run(self) -> None:
        if not self.future.set_running_or_notify_cancel():
            return
        try:
            result = self._fn()
        except BaseException as e:
            self.future.set_exception(e)
        else:
            self.future.set_result(result)


class _Pool(concurrent.futures.Executor):
    """The shared pool: *size* threads, plus one for each thread that
    waits for a hook (:meth:`wait`).

    A waiting thread holds a Nix call open until the loop answers, and
    the answer may need pool work. So the pool does not count it, as
    Java's ForkJoinPool does for managed blocking. It does not run other
    work meanwhile, as :class:`_Home` does: that work belongs to other calls,
    and would run deep inside this call's Nix stack.

    A thread over the count retires after its job. Its Boehm
    registration ends with it (``ThreadExit`` in ``gc.hpp``).

    :meth:`post_to` gives a job to one thread: on a free-threaded build only
    the thread that made an object frees it, so a pool object's last
    reference is dropped on the thread that made it."""

    def __init__(self, size: int, name: str = "huggorm-pool") -> None:
        self._size = size
        self._name = name
        self._lock = threading.Lock()
        # Each thread waits on its own queue, so a job can go to one
        # thread. `_idle` is the threads parked on theirs, last parked
        # first; `_backlog` holds shared work while none is idle.
        self._queues: dict[threading.Thread, queue.SimpleQueue[_Runnable | None]] = {}
        self._idle: list[threading.Thread] = []
        self._backlog: collections.deque[_Runnable] = collections.deque()
        self._threads: set[threading.Thread] = set()
        self._started = 0
        self._waiting = 0
        self._shutdown = False
        _POOLS.add(self)

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> concurrent.futures.Future[Any]:
        job = _Job(functools.partial(fn, *args, **kwargs))
        self.post(job)
        return job.future

    def post(self, job: _Runnable) -> None:
        with self._lock:
            if self._shutdown:
                raise RuntimeError("cannot schedule new futures after shutdown")
            self._give(job)

    def post_to(self, thread: threading.Thread | None, job: _Runnable) -> None:
        """Run *job* on *thread*, or on any thread once that one has
        left the pool."""
        with self._lock:
            if self._shutdown:
                raise RuntimeError("cannot schedule new futures after shutdown")
            mine = self._queues.get(thread) if thread is not None else None
            if mine is None:
                self._give(job)
            else:
                mine.put(job)

    def _give(self, job: _Runnable) -> None:
        """Under the lock: *job* to an idle thread, else to the backlog."""
        if self._idle:
            self._queues[self._idle.pop()].put(job)
        else:
            self._backlog.append(job)
            self._grow()

    def _grow(self) -> None:
        """Under the lock: one more thread, when none is idle and fewer
        run than the size and the waiting threads allow."""
        if not self._idle and len(self._threads) < self._size + self._waiting:
            thread = threading.Thread(target=self._work, name=f"{self._name}_{self._started}")
            self._started += 1
            self._threads.add(thread)
            self._queues[thread] = queue.SimpleQueue()
            thread.start()

    def _work(self) -> None:
        me = threading.current_thread()
        mine = self._queues[me]
        while True:
            with self._lock:
                try:
                    job = mine.get_nowait()
                except queue.Empty:
                    job = None
                if job is None:
                    if len(self._threads) > self._size + self._waiting or (self._shutdown and not self._backlog):
                        self._leave(me)
                        return
                    if self._backlog:
                        job = self._backlog.popleft()
                    else:
                        self._idle.append(me)
            if job is None:
                job = mine.get()
                with self._lock:
                    if me in self._idle:
                        self._idle.remove(me)
                if job is None:
                    continue
            job.run()
            del job

    def _leave(self, me: threading.Thread) -> None:
        """Under the lock: *me* stops. A job posted to it after it
        decided to stop goes to the other threads."""
        self._threads.discard(me)
        mine = self._queues.pop(me)
        while True:
            try:
                left = mine.get_nowait()
            except queue.Empty:
                return
            if left is not None:
                self._give(left)

    def wait(self, done: concurrent.futures.Future[Any], start: Callable[[], None] = lambda: None) -> None:
        """Wait for *done* on a thread of this pool, which counts as
        not running meanwhile. *start* begins what completes *done*."""
        with self._lock:
            self._waiting += 1
            if self._backlog:
                self._grow()
        try:
            start()
            concurrent.futures.wait([done])
        finally:
            with self._lock:
                self._waiting -= 1

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        with self._lock:
            self._shutdown = True
            threads = list(self._threads)
            for thread in self._idle:
                self._queues[thread].put(None)
            self._idle.clear()
        if wait:
            for thread in threads:
                if thread is not threading.current_thread():
                    thread.join()


# Every live pool and home, stopped before the interpreter joins their
# threads: `concurrent.futures.thread` stops its own the same way, and
# an `atexit` hook would run after that join.
_POOLS: weakref.WeakSet[_Pool | _Home] = weakref.WeakSet()


def _stop_pools() -> None:
    for pool in list(_POOLS):
        pool.shutdown(wait=True)


threading._register_atexit(_stop_pools)  # type: ignore[attr-defined]


class _Home(concurrent.futures.Executor):
    """One thread with the evaluator's stack, whose work can also run
    while that thread waits (:meth:`wait`).

    A worker waits so for a hook that the loop answers.
    Work submitted during the wait runs on the waiting thread, as a C++
    call stack runs a nested call. Work queued before the wait stays
    queued, so it still runs after the call that waits.

    Its own thread, not a :class:`ThreadPoolExecutor`: :meth:`_hop` posts a :class:`_Call`
    that settles itself on the loop, and a pool's future would cost a
    second hop per call."""

    def __init__(self, name: str) -> None:
        self._queue: queue.SimpleQueue[_Runnable | None] = queue.SimpleQueue()
        self._lock = threading.Lock()
        self._inbox: queue.SimpleQueue[_Runnable | None] | None = None
        self._shutdown = False
        # The thread holds the queue, not the home, so a home dropped
        # without `shutdown` stops its thread, as a ThreadPoolExecutor's does.
        self._thread = threading.Thread(target=_serve, args=(self._queue,), name=f"{name}_0")
        # The calls running on the thread, outermost first: a call that
        # waits runs the next one on top of it.
        self._calls: list[_Call] = []
        _start_with_eval_stack(self._thread)
        weakref.finalize(self, self._queue.put, None)
        _POOLS.add(self)

    def runs_here(self) -> bool:
        return threading.current_thread() is self._thread

    @contextlib.contextmanager
    def running(self, call: _Call) -> Iterator[None]:
        """On this home's thread: *call* runs on it."""
        with self._lock:
            self._calls.append(call)
        try:
            yield
        finally:
            with self._lock:
                self._calls.remove(call)

    def outermost(self) -> _Call | None:
        """The call this home's thread runs under every other one, or
        None. Determinate Nix evaluates on threads of its own while that
        call waits for them, and a hook one of them reaches belongs to
        it."""
        # nixidae/nixidae#1717
        with self._lock:
            return self._calls[0] if self._calls else None

    def submit(self, fn: Callable[..., Any], /, *args: Any, **kwargs: Any) -> concurrent.futures.Future[Any]:
        job = _Job(functools.partial(fn, *args, **kwargs))
        self.post(job)
        return job.future

    def post(self, job: _Runnable) -> None:
        with self._lock:
            if self._inbox is not None:
                self._inbox.put(job)
                return
            if self._shutdown:
                raise RuntimeError("cannot schedule new futures after shutdown")
            self._queue.put(job)

    def close_after(self, fn: Callable[[], Any]) -> None:
        """Queue *fn* as the last work this home accepts, and refuse
        every submit after it, in one step under the lock. Two steps
        left a gap: work posted between them ran after *fn* dropped the
        target, so it built a fresh one or, through an object the old
        target made, reached into a destroyed one."""
        with self._lock:
            job = _Job(fn)
            if self._inbox is not None:
                self._inbox.put(job)
            else:
                self._queue.put(job)
            if not self._shutdown:
                self._shutdown = True
                self._queue.put(None)

    def shutdown(self, wait: bool = True, *, cancel_futures: bool = False) -> None:
        with self._lock:
            if not self._shutdown:
                self._shutdown = True
                self._queue.put(None)
        if wait and self._thread is not threading.current_thread():
            self._thread.join()

    def wait(self, done: concurrent.futures.Future[Any], start: Callable[[], None] = lambda: None) -> None:
        """Run what is submitted here until *done* completes. Only on
        this executor's own thread, from inside a job it runs.

        *start* runs once the inbox takes work. Whatever completes
        *done* begins there, so a submit it causes cannot reach the
        queue behind this job."""
        inbox: queue.SimpleQueue[_Runnable | None] = queue.SimpleQueue()
        with self._lock:
            outer, self._inbox = self._inbox, inbox
        done.add_done_callback(lambda _: inbox.put(None))
        try:
            start()
            while (job := inbox.get()) is not None:
                job.run()
        finally:
            with self._lock:
                self._inbox = outer
                # A submit after the wake and before the line above.
                while True:
                    try:
                        left = inbox.get_nowait()
                    except queue.Empty:
                        break
                    if left is None:
                        continue
                    if outer is not None:
                        outer.put(left)
                    else:
                        self._queue.put(left)


def _serve(work: queue.SimpleQueue[_Runnable | None]) -> None:
    while (job := work.get()) is not None:
        job.run()
        # Before the next `get`, which may block for as long as the home lives.
        del job


_REQUEST_LOCK = threading.Lock()
_REQUEST_SEQ = 0


def _next_request() -> int:
    """One number per wrapped call, for the life of the process.

    A LOCK rather than :class:`itertools.count`, whose atomicity is a
    CPython implementation detail and not a promise. The cost is paid
    once per call, beside a thread handover that costs far more.

    Never 0. Zero is what a record carries when no wrapped call was on
    the thread that raised it - a fetcher, a file transfer, a build -
    so a real call must never collide with it."""
    global _REQUEST_SEQ
    with _REQUEST_LOCK:
        _REQUEST_SEQ += 1
        return _REQUEST_SEQ


# The hooks of the call this thread runs, for a stub Nix calls here.
_CALLING = threading.local()


# How many `@posted` hooks one call may have queued and not yet run. A
# count, not bytes: a NAR piece is what fills `SinkBuffer`'s 32 KiB, or
# one larger write Nix makes whole. An accessor with no chunked
# `readFile` (dummy://, an in-memory tree) writes each file whole.
_POSTED_WINDOW = 16
WAKE_AGAIN_SECONDS = 1.0
"""How long a cancelled call may stay quiet before the cancel is sent
again: the wake signal is lost when it lands between Nix's interrupt
check and the read that then blocks (``interrupt.hpp``)."""


@dataclasses.dataclass(frozen=True, slots=True)
class _Asked:
    hook: Callable[[], Awaitable[Any]]
    answer: concurrent.futures.Future[Any]
    posted: bool
    # Asked by a thread working for the call, not by the call's own.
    beside: bool


class _Hooks:
    """The async hooks one call's worker asks its awaiting coroutine to
    run, through a stub Nix calls.

    The coroutine runs each on the loop, inside the caller's task, so a
    cancel reaches the hook. The worker waits for the answer through
    its executor: a :class:`_Home` runs new work on it meanwhile, so a hook may
    call the same object back, and the :class:`_Pool` starts a thread in its
    place, so a hook may use the pool.

    The worker and the loop share :attr:`_asked` under :attr:`_lock`. The worker
    wakes the loop only when :attr:`_awake` is off, and the loop turns it off
    only when it finds :attr:`_asked` empty, under the same lock. So a run of
    posted hooks costs one hop to the loop, not one each.

    The worker builds it, at the first hook its call asks, so it holds
    nothing that only the loop's thread can make: *signal* is
    thread-safe and wakes the awaiting coroutine."""

    __slots__ = ("_asked", "_awake", "_broken", "_closed", "_lock", "_posted", "_signal", "executor", "worker")

    def __init__(self, executor: _Home | _Pool, signal: Callable[[], None], worker: threading.Thread | None) -> None:
        self._signal = signal
        self.executor = executor
        # The call's own thread. A hook asked from any other one is
        # Determinate Nix's evaluator working for the call
        # (nixidae/nixidae#1717): it runs beside the others, so their
        # waits overlap.
        self.worker = worker
        self._lock = threading.Lock()
        self._asked: collections.deque[_Asked] = collections.deque()
        self._awake = False
        self._closed = False
        # The first posted hook that failed. The ones after it do not
        # run: a stream with a gap is worse than one that stops.
        self._broken: Exception | None = None
        # Worker side: the answers of posted hooks, oldest first.
        self._posted: collections.deque[concurrent.futures.Future[Any]] = collections.deque()

    def ask(self, hook: Callable[[], Awaitable[Any]]) -> Any:
        """From the worker, or a thread working for it: what *hook*
        answers on the loop."""
        answer: concurrent.futures.Future[Any] = concurrent.futures.Future()
        if threading.current_thread() is self.worker:
            self._wait(answer, lambda: self._put(hook, answer, posted=False))
        else:
            # Not `executor.wait`: a home runs its queue only on its own thread.
            self._put(hook, answer, posted=False, beside=True)
            concurrent.futures.wait([answer])
        return answer.result()

    def post(self, hook: Callable[[], Awaitable[Any]]) -> None:
        """From the worker: queue *hook* and go on. A full window waits
        for the oldest. A failure raises here, at a later post, or at
        :meth:`flush`."""
        if isinstance(self.executor, _Home):
            # A posted hook runs while this thread works rather than
            # waits, so a call it makes to this thread queues behind the
            # call that waits for the hook, and neither ends.
            self.ask(hook)
            return
        while self._posted and (self._posted[0].done() or len(self._posted) >= _POSTED_WINDOW):
            self._wait(self._posted[0])
            self._posted.popleft().result()
        answer: concurrent.futures.Future[Any] = concurrent.futures.Future()
        self._put(hook, answer, posted=True)
        self._posted.append(answer)

    def flush(self) -> BaseException | None:
        """From the worker, as its call ends: wait until every posted
        hook has run, and answer the first failure."""
        failure: BaseException | None = None
        while self._posted:
            self._wait(self._posted[0])
            done = self._posted.popleft()
            if failure is None:
                failure = done.exception()
        return failure

    def _wait(self, done: concurrent.futures.Future[Any], start: Callable[[], None] = lambda: None) -> None:
        self.executor.wait(done, start)

    def _put(
        self,
        hook: Callable[[], Awaitable[Any]],
        answer: concurrent.futures.Future[Any],
        posted: bool,
        beside: bool = False,
    ) -> None:
        with self._lock:
            if self._closed:
                answer.set_exception(_cancelled())
                return
            self._asked.append(_Asked(hook, answer, posted, beside))
            if self._awake:
                return
            self._awake = True
        self._signal()

    async def run_asked(self, beside: TaskGroup) -> None:
        """Run every hook asked so far: the worker's in order, and each
        one a thread working for it asked in a task of *beside*."""
        while True:
            with self._lock:
                if not self._asked:
                    self._awake = False
                    return
                asked = self._asked.popleft()
            if asked.beside:
                beside.start_soon(self._run, asked)
            else:
                await self._run(asked)

    async def _run(self, asked: _Asked) -> None:
        if asked.posted and self._broken is not None:
            asked.answer.set_exception(self._broken)
            return
        try:
            result = await asked.hook()
        except Exception as e:
            if asked.posted:
                self._broken = e
            asked.answer.set_exception(e)
        except BaseException:
            asked.answer.set_exception(_cancelled())
            raise
        else:
            asked.answer.set_result(result)

    def close(self) -> None:
        """Fail every hook asked, and every one asked later: the
        coroutine that runs them was cancelled, or its call ended."""
        with self._lock:
            self._closed = True
            asked, self._asked = self._asked, collections.deque()
        for each in asked:
            each.answer.set_exception(_cancelled())


@functools.cache
def _classes() -> types.ModuleType:
    """The emitted :mod:`_classes`: each served class's async form and each
    ``@calls_back`` binding, by declared name.

    At first use, as :func:`_stub_class` reads :mod:`_policy`: :mod:`_classes` exists
    only beside the copy the build writes, and it imports every async
    class, each of which imports this module."""
    return importlib.import_module(f"{__package__}._classes")


def _cancelled() -> RuntimeError:
    return RuntimeError("the call that asked for this hook was cancelled")


def _adapted(spec: Call | Local, args: list[Any], home: _Home | None) -> list[Any]:
    """Each argument a ``@calls_back`` parameter takes, as Nix can call
    it. A :class:`Local` spec declares no parameter of that kind."""
    if isinstance(spec, Local):
        return args
    return [
        adapt(_classes().CALLED_BACK[a.type.name], x, home) if a.type.kind is WireKind.CLIENT else x
        for a, x in zip(spec.args, args, strict=True)
    ]


def answering(obj: Any, hook: Hook) -> Callable[..., Any]:
    """*obj*'s method for *hook*. An object that lacks a ``@batch_of``
    hook answers it with its item hook, once for each argument, in
    order."""
    name = hook.call.name
    if not hook.batch_of or hasattr(obj, name):
        method: Callable[..., Any] = getattr(obj, name)
        return method
    item = getattr(obj, hook.batch_of)

    async def batch(items: list[Any]) -> list[Any]:
        answers = []
        for x in items:
            answer = item(x)
            answers.append(await answer if inspect.isawaitable(answer) else answer)
        return answers

    return batch


def adapt(base: type, obj: Any, home: _Home | None = None) -> Any:
    """*obj* as Nix can call it: itself when it is a *base*, else a
    stub whose hooks run *obj*'s async methods. *home* is the thread of
    the object it is handed to: a hook on a thread no call runs on goes
    to the call that runs there."""
    if obj is None or isinstance(obj, base):
        return obj
    return _stub_class(base)(obj, home)


@functools.cache
def _stub_class(base: type) -> type:
    """A subclass of *base* whose every hook asks the running call. A
    class attribute per hook, because nanobind's trampoline finds an
    override on the type."""
    # By name: this file is a payload, and `_policy` exists only beside
    # the copy the build writes.
    callbacks = importlib.import_module(f"{__package__}._policy").CALLBACKS

    def __init__(self: Any, target: Any, home: _Home | None) -> None:
        base.__init__(self)
        self._target = target
        self._home = home

    def hook(spec: Hook) -> Callable[..., Any]:
        name = spec.call.name

        def call(self: Any, *args: Any) -> Any:
            own: _Call | None = getattr(_CALLING, "hooks", None)
            hooks = own if own is not None or self._home is None else self._home.outermost()
            if hooks is None:
                raise RuntimeError(f"{name} is an async hook, and no huggorm call runs on this thread to run it from")
            run = functools.partial(answering(self._target, spec), *args)
            if spec.posted and own is not None:
                hooks.post(run)
                return None
            return hooks.ask(run)

        return functools.update_wrapper(call, getattr(base, name))

    namespace = {"__init__": __init__, **{h.call.name: hook(h) for h in callbacks[base.__name__]}}
    return types.new_class(f"Hooked{base.__name__}", (base,), {}, lambda ns: ns.update(namespace))


def pooled(base: type, obj: Any) -> Any:
    """*obj* as an async program awaits it: itself when it is not a
    *base*, else an object whose hooks run *obj*'s on the shared pool.
    The inverse of :func:`adapt`.

    On the loop, a sync hook holds the loop until it answers, as a
    whole tree read to send it does. A failure the hook raises is
    raised as itself, as on the loop. Every ``@calls_back`` class is a
    pool class (:func:`called_back_on_the_pool`)."""
    # nixidae/nixidae#1688
    if not isinstance(obj, base):
        return obj
    return _pooled_class(base)(obj)


@functools.cache
def _pooled_class(base: type) -> type:
    callbacks = importlib.import_module(f"{__package__}._policy").CALLBACKS

    def __init__(self: Any, target: Any) -> None:
        self._target = target

    def hook(name: str) -> Callable[..., Any]:
        async def call(self: Any, *args: Any) -> Any:
            def run() -> Any:
                try:
                    return getattr(self._target, name)(*args)
                except Exception as e:
                    if isinstance(e, TypedError):
                        raise
                    return _Raised(e)

            outcome = await _hop(_shared_pool(), name, run)
            if isinstance(outcome, _Raised):
                raise outcome.error
            return outcome

        return functools.update_wrapper(call, getattr(base, name), updated=())

    namespace = {"__init__": __init__, **{h.call.name: hook(h.call.name) for h in callbacks[base.__name__]}}
    return types.new_class(f"Pooled{base.__name__}", (), {}, lambda ns: ns.update(namespace))


class _InRequest:
    """Name the call, ON the thread that runs it.

    Every wrapped call enters C++ through one of three places, and all
    three use this: a record raised anywhere else carries 0, and that
    has to mean "nix's own thread" rather than "a hole in the
    chokepoint".

    The id is allocated on the LOOP thread and passed in, because
    the thread that runs the call carries no context of the loop's -
    so an explicit argument is the only plumbing that works.

    The bindings are imported here rather than at module scope,
    exactly as :func:`_release_gc_thread` does it: the runtime otherwise
    knows nothing about them."""

    __slots__ = ("_hooks", "_outer", "_previous", "_previous_traceparent", "_request", "_traceparent")

    def __init__(self, request: int, hooks: _Call | None = None, traceparent: str = "") -> None:
        self._request = request
        self._previous = 0
        self._hooks = hooks
        self._outer: _Call | None = None
        self._traceparent = traceparent
        self._previous_traceparent = ""

    def __enter__(self) -> None:
        import huggorm_bindings

        self._previous = huggorm_bindings.begin_request(self._request)
        if self._traceparent:
            self._previous_traceparent = huggorm_bindings.swap_traceparent(self._traceparent)
        self._outer = getattr(_CALLING, "hooks", None)
        _CALLING.hooks = self._hooks

    def __exit__(self, kind: object, *exc: object) -> None:
        import huggorm_bindings

        try:
            # The call ends only once its posted hooks have run.
            failure = self._hooks.flush() if self._hooks is not None else None
            if failure is not None and kind is None:
                raise failure
        finally:
            _CALLING.hooks = self._outer
            if self._traceparent:
                huggorm_bindings.swap_traceparent(self._previous_traceparent)
            # Pushes the "finalized" marker for the id that is ending, and
            # puts back whatever this thread was inside before.
            huggorm_bindings.end_request(self._previous)


class _Call:
    """One wrapped call, between the loop and the thread that runs it.

    The thread settles it with one :meth:`call_soon_threadsafe`. :attr:`wake` is
    only a signal, and a cancel cancels it while the thread still
    runs, so whether the thread is done is :attr:`finished`, which only the
    loop writes.

    It is what :attr:`_CALLING.hooks` holds while it runs, and builds its
    :class:`_Hooks` only when a hook first asks: most calls ask none."""

    __slots__ = (
        "_closed",
        "_error",
        "_executor",
        "_fn",
        "_label",
        "_lock",
        "_result",
        "_started",
        "_withdrawn",
        "finished",
        "hooks",
        "loop",
        "request",
        "thread",
        "traceparent",
        "wake",
    )

    def __init__(
        self,
        loop: asyncio.AbstractEventLoop,
        executor: _Home | _Pool,
        label: str,
        request: int,
        fn: Callable[[], Any],
        traceparent: str = "",
    ) -> None:
        self.loop = loop
        self._executor = executor
        self._label = label
        self.request = request
        self._fn = fn
        self.traceparent = traceparent
        self._lock = threading.Lock()
        self._closed = False
        self._started = False
        self._withdrawn = False
        self.hooks: _Hooks | None = None
        self.thread: threading.Thread | None = None
        self.wake: asyncio.Future[None] = loop.create_future()
        self.finished = False
        self._result: Any = None
        self._error: BaseException | None = None

    def run(self) -> None:
        """On the worker. :func:`_typed` inline: a generator context costs
        0.76 µs a call, measured beside a 20 µs hop."""
        with self._lock:
            if self._withdrawn:
                return
            self._started = True
            self.thread = threading.current_thread()
        home = self._executor if isinstance(self._executor, _Home) else None
        try:
            with (
                _InRequest(self.request, self, self.traceparent),
                home.running(self) if home else contextlib.nullcontext(),
            ):
                result = self._fn()
        except Exception as e:
            outcome: tuple[Any, BaseException | None] = (None, _typed_failure(self._label, e))
        except BaseException as e:
            outcome = (None, e)
        else:
            outcome = (result, None)
        # The loop is closed, so nothing awaits this call.
        with contextlib.suppress(RuntimeError):
            self.loop.call_soon_threadsafe(self._settle, *outcome)

    def _settle(self, result: Any, error: BaseException | None) -> None:
        self._result, self._error = result, error
        self.finished = True
        self._signal()

    def _signal(self) -> None:
        if not self.wake.done():
            self.wake.set_result(None)

    def _signal_soon(self) -> None:
        self.loop.call_soon_threadsafe(self._signal)

    def _hooks(self) -> _Hooks:
        with self._lock:
            if self.hooks is None:
                self.hooks = _Hooks(self._executor, self._signal_soon, self.thread)
                if self._closed:
                    self.hooks.close()
            return self.hooks

    def ask(self, hook: Callable[[], Awaitable[Any]]) -> Any:
        return self._hooks().ask(hook)

    def post(self, hook: Callable[[], Awaitable[Any]]) -> None:
        self._hooks().post(hook)

    def flush(self) -> BaseException | None:
        return None if self.hooks is None else self.hooks.flush()

    def close(self) -> None:
        """On the loop, once cancelled: fail every hook asked and every
        one asked later."""
        with self._lock:
            self._closed = True
            hooks = self.hooks
        if hooks is not None:
            hooks.close()

    def withdraw(self) -> bool:
        """On the loop, once cancelled: whether no thread has started
        this call. Then none will: the thread that dequeues it skips it."""
        # A call queued behind a busy executor reaches no
        # `checkInterrupt`, so a wait for it to finish waits for the
        # whole queue (nixidae/nixidae#1672).
        with self._lock:
            if self._started:
                return False
            self._withdrawn = True
        self.finished = True
        return True

    def outcome(self) -> Any:
        error, self._error = self._error, None
        if error is not None:
            raise error
        result, self._result = self._result, None
        return result


async def _until_done(call: _Call) -> Any:
    """Await *call* on its thread, and stop it when cancelled.

    Cancelling the awaiting task does not stop a thread that is
    already running. So on cancellation this marks the request
    cancelled, which Nix sees at its next ``checkInterrupt`` on that
    thread; the thread is woken from a blocking read, and woken again
    each :data:`WAKE_AGAIN_SECONDS` it stays quiet.

    Then it waits again, shielded, until the thread has stopped. A
    caller whose cancellation returned while the evaluator still ran
    would queue its next call behind that work. The outcome of the
    stopped work is discarded: the caller was cancelled, and the
    cancellation is what it gets.

    Meanwhile it runs every async hook the worker asks for. A cancel
    fails the hook that runs and refuses the next, so a worker that
    waits for one stops too, and the shielded wait ends."""
    try:
        async with anyio.create_task_group() as beside:
            while True:
                await call.wake
                if call.finished:
                    break
                # Before the hooks run: a hook asked after `run_asked` finds
                # the queue empty signals this one.
                call.wake = call.loop.create_future()
                if call.hooks is not None:
                    await call.hooks.run_asked(beside)
        # A thread working for the call that asks now has outlived it.
        call.close()
    except BaseException:
        import huggorm_bindings

        call.close()
        if call.withdraw():
            huggorm_bindings.forget_request(call.request)
            raise
        huggorm_bindings.cancel_request(call.request)
        try:
            with anyio.CancelScope(shield=True):
                while not call.finished:
                    # Cancelled with the task, or by the last quiet wait.
                    if call.wake.done():
                        call.wake = call.loop.create_future()
                    with anyio.move_on_after(WAKE_AGAIN_SECONDS) as quiet:
                        await call.wake
                    if quiet.cancelled_caught:
                        # The wake signal can land before the thread blocks: send it again.
                        huggorm_bindings.cancel_request(call.request)
        finally:
            huggorm_bindings.forget_request(call.request)
        raise
    return call.outcome()


async def _hop(executor: _Home | _Pool, label: str, fn: Callable[[], Any]) -> Any:
    """Run *fn* on *executor* as one wrapped call: named, with its
    hooks run on the loop, stopped when cancelled, and failing as
    :func:`typed_or_internal` says.

    The request is allocated HERE, on the loop thread, and passed in:
    the worker carries no context, so a contextvar set on this side
    would not reach the thread that does the work."""
    # Post before the first await: a home thread runs its calls in the
    # order they arrive (nixidae/nixidae#740).
    traceparent = _TRACEPARENT() if _TRACEPARENT is not None else ""
    call = _Call(asyncio.get_running_loop(), executor, label, _next_request(), fn, traceparent)
    executor.post(call)
    return await _until_done(call)


def _refuse_foreign(callee: Any, arg: Any, x: Any) -> None:
    """Refuse a proxy that belongs to another isolation.

    An affine object IS its own isolation. A ``nix::Value`` is only
    meaningful to the ``EvalState`` that allocated it - an attribute
    name is a ``Symbol``, an index into that state's own table - so
    handing one to a second state reads whatever that state's table
    holds at the same index. Not an error there: a wrong answer, or a
    crash.

    The EXECUTOR is the identity, not the runner. A value produced by
    a state gets an :class:`AttachedRunner` over the producer's executor, so
    two objects belong to the same isolation exactly when they run on
    the same thread - which is also why one state per thread is the
    rule this can be checked against.

    Only between two DEDICATED-thread runners. A pool object is
    thread-safe by declaration and belongs to no isolation, so passing
    a Store to a state's method is not this.

    Enforced HERE and not in the binding, and Carl decided that: the
    async layer is the lowest one that manages threads for a caller,
    so it is where a library user meets the rule. A caller using the
    sync binding directly is on their own - the C++ is exactly as
    permissive as libexpr, which has no such rule of its own.
    """
    if not (callee.dedicated_thread and arg.dedicated_thread):
        return
    if callee._executor() is arg._executor():
        return
    raise TypeError(
        f"{type(x).__name__} belongs to another EvalState. A value is "
        f"only meaningful to the state that allocated it, because an "
        f"attribute name is an index into that state's own symbol "
        f"table - so this would read the wrong table rather than fail. "
        f"Force it to data and copy it across, or do the work on the "
        f"state that owns it."
    )


def unwrap_arg(x: Any) -> Any:
    """Normalize one argument: an async wrapper contributes its target
    object, anything else passes through. Used for method arguments and
    for constructor args replayed by a lazy factory.

    Wire-value types cross boundaries as COPIES - the local emulation
    of serialization, so a future remote transport changes nothing
    about aliasing semantics. Requires the sync binding to expose
    __copy__; immutable types should always do so."""
    r = getattr(x, "_backend", None)
    if r is None:
        return x
    if not isinstance(r, BaseRunner):
        raise TypeError(f"{type(x).__name__} is a handle on a server, and an in-process call needs the object itself")
    obj = r.ensure()
    # Every wrapper the build emits states `_copied`, so a missing one
    # is an AttributeError rather than a proxy by default.
    if x._copied:
        return copy.copy(obj)
    return obj


def _check_isolation(callee: Any, args: Iterable[Any]) -> None:
    """Every argument of one call, against the isolation receiving it.

    BEFORE the executor hop and before :func:`_materialize_args`, which is
    why it is here rather than inside :func:`unwrap_arg`. Two reasons, and
    the first is the one that made it move: :func:`_hop` wraps anything
    it catches in an :class:`InternalError`, so a refusal raised down there
    reached a caller as "force failed" with the reason buried in a
    cause. A rule the caller has to act on may not arrive as an
    internal bug. The second is cheaper: refusing costs no thread
    handover, and materializes nothing on behalf of a call that will
    not happen.

    :meth:`run` is NOT checked, and needs no check: it takes a FUNCTION
    rather than wrapper arguments, so there is nothing to compare.
    Its one caller walks the target's own value on the target's own
    thread. :func:`call_function` is not checked either - a free function
    belongs to no isolation, so there is nothing for an argument to
    be foreign TO."""
    for x in args:
        r = getattr(x, "_backend", None)
        if r is None:
            continue
        if not isinstance(r, BaseRunner):
            # One class holds either backend, so the location is
            # checked here, not by a typechecker (nixidae/nixidae#563).
            raise TypeError(
                f"{type(x).__name__} is a handle on a server, and an in-process call needs the object itself"
            )
        if x._copied:
            # A wire value crosses as a COPY, so it carries no tie to
            # whatever made it. That is the one crossing the rule
            # allows - forced into data and copied.
            #
            # UNREACHABLE TODAY, and measured: removing this branch
            # fails nothing, because every wire value in the corpus is
            # produced by a POOL class and the guard below already
            # skips those. It stays because it is the rule rather than
            # an optimisation - the day an affine class returns a wire
            # value, refusing the copy would be wrong. Said here so it
            # is not read as covered (nixidae/nixidae#612's lesson).
            continue
        _refuse_foreign(callee, r, x)


async def _materialize_args(args: list[Any]) -> None:
    """Give every wrapper argument something to unwrap.

    Each one constructs on ITS OWN thread, one at a time, before the
    call hops to the callee's thread. No runner's thread is held while
    this runs, so an affine callee waiting on an affine argument cannot
    deadlock."""
    for a in args:
        r = getattr(a, "_backend", None)
        if isinstance(r, BaseRunner) and r._obj is None:
            await r.materialize()


class BaseRunner:
    # Dedicated-thread runners (affine/attached) may only construct on
    # their own thread; pool runners may construct anywhere.
    dedicated_thread = False

    def __init__(self, factory: Callable[[], Any] | None, obj: Any = None) -> None:
        # Either a lazy factory (constructed on first use, on this
        # runner's thread) or an already-built obj — never both.
        self._factory = factory
        self._obj: Any = obj
        self._construct_error: BaseException | None = None
        # Pool runners admit concurrent first-calls; this lock makes
        # check-and-construct atomic so the factory runs exactly once.
        self._construct_lock = threading.Lock()
        self.last_worker_name: str | None = None
        self.last_worker_ident: int | None = None
        self.born_thread_name: str | None = None
        # The thread the factory ran on; None for an adopted object.
        self._made_on: threading.Thread | None = None
        self.workers_seen: set[str] = set()

    @classmethod
    def adopt(cls, obj: Any, parent: BaseRunner) -> BaseRunner:
        """A runner of this kind over *obj*, which *parent*'s call
        produced. The build picks the class from the produced type's
        declared execution."""
        return cls(None, obj=obj)

    def _resolve(self) -> Any:
        # Runs inside a worker thread. First call constructs the object
        # on whichever thread this runner owns (affine) or a pool thread.
        # Double-checked: the fast path skips the lock once constructed.
        if self._obj is not None:
            return self._obj
        with self._construct_lock:
            if self._obj is None:
                if self._construct_error is not None:
                    # Factory already failed once; re-raise without retrying.
                    raise self._construct_error
                if self._factory is None:
                    raise RuntimeError(f"{type(self).__name__}: the object is closed")
                try:
                    self._obj = self._factory()
                except Exception as e:
                    self._construct_error = e
                    raise
                self.born_thread_name = threading.current_thread().name
                self._made_on = threading.current_thread()
        return self._obj

    def ensure(self) -> Any:
        """Return the underlying object, constructing it if needed.
        Used when a wrapper is passed as an argument to another wrapper:
        the sync binding wants the raw target, not the async handle.

        Construction normally happens on the runner's own thread via
        _invoke -> _resolve. This method therefore runs OFF-home by
        definition, so a dedicated-thread runner refuses to construct
        here: silently building an affine object on a foreign thread is
        exactly the corruption this layer exists to prevent."""
        if self.dedicated_thread and self._obj is None:
            if self._construct_error is not None:
                raise self._construct_error
            raise TypeError(
                "affine wrapper used as an argument before its first "
                "call: it can only be constructed on its own thread. "
                "Call a method on it first, or declare the type 'pool'."
            )
        return self._resolve()

    @staticmethod
    def _unwrap(args: Iterable[Any]) -> list[Any]:
        # A wrapper argument contributes its target object.
        return [unwrap_arg(a) for a in args]

    def _invoke(self, method: str, args: list[Any]) -> Any:
        """Call *method* on the target, on the thread this runs on. The
        bindings bind methods only, so a non-callable attribute fails
        here rather than reading as a value."""
        try:
            return getattr(self._resolve(), method)(*self._unwrap(args))
        finally:
            cur = threading.current_thread()
            self.last_worker_name = cur.name
            self.last_worker_ident = cur.ident
            self.workers_seen.add(cur.name)

    def _executor(self) -> _Home | _Pool:
        raise NotImplementedError

    async def aclose(self) -> None:
        """Release whatever this runner owns. Every subclass has always
        had one; the base did not declare it, so every emitted wrapper
        called an attribute that formally did not exist."""
        raise NotImplementedError

    async def materialize(self) -> None:
        """Construct the target on this runner's OWN thread.

        ensure() refuses to build a dedicated-thread object, because it
        runs off-home by definition. That is right, and it left a hole:
        an affine wrapper could not be passed as an argument until
        something else had happened to construct it. So describe(store)
        worked or failed depending on whether the caller had touched
        the store first - in process and over the wire alike.

        The fix is not to relax the refusal but to satisfy it. This
        hops to the runner's own executor and constructs there, exactly
        as a real call would, so by the time unwrap_arg sees the
        wrapper there is an object to take."""
        if self._obj is not None:
            return
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._executor(), self._resolve)

    async def run(self, fn: Callable[[Any], Any]) -> Any:
        """Run one function against the target, on the target's own
        executor.

        :meth:`call` runs one declared method, which costs a thread
        handover per call. This is for work that has to visit an object
        many times - walking a value that holds values - and must not
        pay a handover for every visit. The function runs on the home
        thread, so everything it touches is on that thread too."""
        return await _hop(self._executor(), "run", lambda: fn(self._resolve()))

    def _adopted(self, returns: Wire | None, result: Any) -> Any:
        """*result* in its async form when the call returns a served
        class, which then runs as that class's execution says."""
        if result is None or returns is None or returns.kind is not WireKind.PROXY:
            return result
        return _classes().CLASSES[returns.name]._adopt(result, self)

    def _adapted_args(self, spec: Call | Local, args: list[Any]) -> list[Any]:
        # Asked only when a stub needs it: not every runner has an executor.
        if isinstance(spec, Local) or all(a.type.kind is not WireKind.CLIENT for a in spec.args):
            return args
        executor = self._executor()
        return _adapted(spec, args, executor if isinstance(executor, _Home) else None)

    async def call(self, spec: Call | Local, args: list[Any]) -> Any:
        args = self._adapted_args(spec, args)
        _check_isolation(self, args)
        # A dedicated thread runs its calls in the order they arrive here,
        # so nothing may await before the submit (nixidae/nixidae#740). Its
        # arguments build in `_invoke` instead: a pool object builds on
        # any thread, and `_check_isolation` refused every affine one
        # that lives on another thread.
        if not self.dedicated_thread:
            await _materialize_args(args)
        return self._adopted(
            spec.returns, await _hop(self._executor(), spec.name, lambda: self._invoke(spec.name, args))
        )


def _release_gc_thread() -> None:
    """Run ON a dying dedicated thread, as its last action.

    The bindings are imported here rather than at module scope: the
    runtime otherwise knows nothing about them, and this is the one
    thing it cannot do without them."""
    import huggorm_bindings

    huggorm_bindings.gc_release_thread()


class AffineRunner(BaseRunner):
    """All operations (including construction) run on one dedicated thread."""

    dedicated_thread = True

    def __init__(self, factory: Callable[[], Any], name: str = "huggorm-affine") -> None:
        super().__init__(factory)
        self._pool = _Home(name)
        self._closed = False

    def _executor(self) -> _Home | _Pool:
        return self._pool

    @classmethod
    def adopt(cls, obj: Any, parent: BaseRunner) -> BaseRunner:
        """An affine object stays on the thread that made it, so it
        runs on its producer's executor."""
        if isinstance(parent, AffineRunner | AttachedRunner):
            return AttachedRunner(obj, parent)
        raise TypeError(
            "affine return type produced on a pool runner: the object has "
            "no home thread. Declare it 'pool' or produce it from an "
            "affine wrapper."
        )

    async def aclose(self) -> None:
        # The dedicated thread is about to die, so it has to leave the
        # collector's list first - on itself, as its last GC action.
        # Skipping that left a dead thread registered, and the next
        # collection aborted the whole process (the server's reaper
        # closes affine wrappers, so this reached production paths).
        # Queued and the executor shut in one step (close_after), so it
        # is the last work this single-worker executor accepts and runs. It drops the object
        # first, so a C++ destructor runs on its own thread too.
        # A second close returns: a session closes every state it made,
        # also one its caller closed first, and a pool that is shut down
        # refuses the submit.
        if self._closed:
            return
        self._closed = True
        self._pool.close_after(self._retire)
        # The wait lasts as long as the work still queued, which is an
        # evaluation when a server closes a dropped state. On the loop
        # it stalled every other client (nixidae/nixidae#715).
        await anyio.to_thread.run_sync(lambda: self._pool.shutdown(wait=True))

    def _retire(self) -> None:
        self._obj = None
        # A call that still arrives raises "closed" rather than building
        # a second target from the factory.
        self._factory = None
        _release_gc_thread()


class PoolRunner(BaseRunner):
    """Operations run on a shared pool. Target must be thread-safe."""

    def _executor(self) -> _Home | _Pool:
        return _shared_pool()

    async def aclose(self) -> None:
        """Drop the object. The shared pool outlives the wrapper; the object
        does not, and a closed runner builds no fresh one."""
        # A remote store holds its daemon connections until it is destroyed:
        # `RemoteStore::shutdownConnections` closes no descriptor. Kept until
        # a collection, each closed store left its sockets open, and pynixd's
        # `tests/client` ran out of descriptors (nixidae/nixidae#1249).
        #
        #
        # The thread that made the object drops it, and the loop never
        # holds it. On a free-threaded build only the thread that made an
        # object frees it: a reference another thread drops waits until
        # that thread next runs Python, which an idle pool thread does not
        # (nixidae/nixidae#1395). An adopted object's maker is not known,
        # so any pool thread drops it.
        self._factory = None
        job = _Job(self._retire)
        _shared_pool().post_to(self._made_on, job)
        await asyncio.wrap_future(job.future)

    def _retire(self) -> None:
        self._obj = None


class InlineRunner(BaseRunner):
    """Operations run on the calling thread, with no request.

    For a pool class none of whose methods can wait. A hop would buy
    neither a home thread nor a released GIL. A request id would make
    :func:`end_request` push a "finalized" marker from a pool thread, which
    has no queue, so the marker falls through to the process queue -
    one per call, and a log drain calls every :data:`LOG_POLL`."""

    async def call(self, spec: Call | Local, args: list[Any]) -> Any:
        args = self._adapted_args(spec, args)
        _check_isolation(self, args)
        await _materialize_args(args)
        with _typed(spec.name):
            result = self._invoke(spec.name, args)
        return self._adopted(spec.returns, result)

    async def run(self, fn: Callable[[Any], Any]) -> Any:
        return fn(self.ensure())

    async def materialize(self) -> None:
        self._resolve()

    async def aclose(self) -> None:
        return None


class AttachedRunner(BaseRunner):
    """
    Wraps an already-constructed object and runs every operation on
    ANOTHER runner's executor. Used for affine returned types: the child
    inherits the producer's dedicated thread, so its ops serialize with
    the producer's own.
    """

    dedicated_thread = True

    def __init__(self, obj: Any, parent: BaseRunner) -> None:
        super().__init__(factory=None, obj=obj)
        self._parent = parent
        # Best knowledge: the producer's last worker is where obj was born.
        self.born_thread_name = parent.last_worker_name

    def _executor(self) -> _Home | _Pool:
        return self._parent._executor()

    async def aclose(self) -> None:
        # Nothing to shut down: the executor is shared with the parent,
        # and the underlying C++ object dies with this wrapper.
        self._obj = None


class Client(Protocol):
    """What a :class:`Remote` needs from its client. The client owns the
    connection, the codec and the handle's lifetime."""

    async def invoke(self, spec: Call, handle_id: str | None, args: list[Any]) -> Any: ...

    async def release(self, handle: Remote) -> None: ...


class Remote:
    """A backend on a server: one handle, through one client.

    *handle_id* is None once the lease is given back, and the client
    refuses a call through it with a message that says so."""

    def __init__(self, client: Client, handle_id: str) -> None:
        self.client = client
        self.handle_id: str | None = handle_id

    async def call(self, spec: Call | Local, args: list[Any]) -> Any:
        if isinstance(spec, Local):
            raise TypeError(f"{spec.name} runs only in process: {spec.refusal}")
        return await self.client.invoke(spec, self.handle_id, args)

    async def aclose(self) -> None:
        """Give the lease back. The server's object is what goes."""
        await self.client.release(self)


# Where a generated object's calls run. A closed set, so a check of
# the location is an `isinstance`, not a probe for an attribute.
Backend = BaseRunner | Remote


class _Raised:
    """What a :meth:`run` function raised that no declaration names. It
    crosses as itself, not as an :class:`InternalError`: it is the caller's
    own code that raised it."""

    __slots__ = ("error",)

    def __init__(self, error: Exception) -> None:
        self.error = error


def _sync_object(result: Any, bindings: types.ModuleType, seen: set[int]) -> str | None:
    """The declared name of a sync binding object inside *result*, or
    None. Only through the containers Python builds data from."""
    kind = type(result)
    if kind.__name__ in _classes().CLASSES and getattr(bindings, kind.__name__, None) is kind:
        return kind.__name__
    if not isinstance(result, list | tuple | set | frozenset | dict) or id(result) in seen:
        return None
    seen.add(id(result))
    parts: Iterable[Any] = [*result.keys(), *result.values()] if isinstance(result, dict) else result
    return next((n for p in parts if (n := _sync_object(p, bindings, seen)) is not None), None)


async def run_on(backend: Backend, fn: Callable[[Any], T]) -> T:
    """*fn* against the object, on the object's own thread, as one
    call. Each Nix call *fn* makes costs what the sync binding costs,
    not a thread handover.

    In process only: a function cannot cross to a server. A cancel
    stops *fn* at its next Nix call, because the call runs under one
    request. A sync object in the result is refused, and dropped on
    its own thread: on the caller's thread it would break the rule
    that one ``EvalState``'s objects stay on its thread."""
    if not isinstance(backend, BaseRunner):
        raise TypeError(
            "run takes a function, and a function cannot cross to a server. "
            "Use the client's realize or value, or the declared calls."
        )

    import huggorm_bindings

    def checked(obj: Any) -> T | _Raised:
        try:
            result = fn(obj)
        except Exception as e:
            if isinstance(e, TypedError):
                raise
            return _Raised(e)
        name = _sync_object(result, huggorm_bindings, set())
        if name is None:
            return result
        return _Raised(
            TypeError(
                f"run returned a sync {name}, which belongs to the thread that made it. "
                f"Return data, or take the async object from a declared call."
            )
        )

    outcome: T | _Raised = await backend.run(checked)
    if isinstance(outcome, _Raised):
        raise outcome.error
    return outcome


async def call_function(spec: Call | Local, fn: Callable[..., Any], args: list[Any]) -> Any:
    """Run a module-level binding function on the shared pool.

    Free functions have no instance, so there is no runner to own them
    and no lazy construction to do - only the executor hop and the same
    error policy every wrapped call gets. Arguments still go through
    :func:`unwrap_arg`: a caller holding an async wrapper passes it here exactly
    as it would to a method. *spec* adapts the arguments and adopts the
    return as a method's does, with the pool as the producer."""
    args = _adapted(spec, args, None)
    await _materialize_args(args)
    return PoolRunner(None)._adopted(
        spec.returns, await _hop(_shared_pool(), fn.__name__, lambda: fn(*[unwrap_arg(a) for a in args]))
    )
