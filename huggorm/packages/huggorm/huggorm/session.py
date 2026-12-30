"""Two scopes onto Nix, and the objects each one made.

A session owns a default store URI and every store and evaluator
handed out from it. Two sessions with different URIs coexist in one
process. An evaluator only accepts a store from its own session.

:class:`AsyncSession` is local: wrappers build lazily, so :meth:`store` and
:meth:`eval` are plain methods. :class:`AsyncRemoteSession` builds over RPC, so
its two are coroutines. That asymmetry is honest rather than agreed:
making the local pair async would pretend to do work, and a remote
build cannot be sync. Each flavour has its own protocol for that
reason; the objects they hand out already share one.

Both scopes stream what Nix says while it works. :meth:`logs` passes the
records through as they arrive; :meth:`capture` collects them for the
length of a block.
"""

from __future__ import annotations

import contextlib
import logging
import os
import weakref
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, TypeVar, runtime_checkable

import anyio

from huggorm_bindings import boehm_gc
from huggorm_generated import (
    AsyncEvalState,
    AsyncStore,
    collect_garbage,
    subscribe_process_logs,
    unsubscribe_process_logs,
)
from huggorm_generated._runtime import Remote

from . import transport
from .lifecycle import ShareMode
from .logbus import LOG_CAPACITY, LOG_LEVEL, Fanout, Reader
from .remote import NixClient, connect

if TYPE_CHECKING:
    from huggorm_bindings import FileContents, LogRecord, Store

logger = logging.getLogger(__name__)

T = TypeVar("T")

LogBatch = tuple[list["LogRecord"], int]
"""One drain: the records waiting, and how many the bound refused.

*dropped* is cumulative over the subscription, so a reader that
missed a batch still sees the number grow. A reader wanting the
per-batch figure subtracts.
"""


@dataclass
class CapturedLogs:
    """What Nix said while a :meth:`capture` block ran.

    :attr:`records` in arrival order; :attr:`dropped` the highest count any drain
    reported, so a quiet capture and a lossy one read differently.
    """

    records: list[LogRecord]
    dropped: int = 0


_FANOUTS: weakref.WeakKeyDictionary[AsyncEvalState, Fanout] = weakref.WeakKeyDictionary()


def _fanout(state: AsyncEvalState) -> Fanout:
    """This state's fan-out, made on first use and kept while the
    state lives.

    The fan-out holds the state WEAKLY: :data:`_FANOUTS` is keyed weakly by
    it, and a strong reference here would keep the key alive forever."""
    fan = _FANOUTS.get(state)
    if fan is None:
        ref = weakref.ref(state)

        async def open_sub(capacity: int, level: int) -> Any:
            live = ref()
            assert live is not None, "a joining caller holds the state"
            return await live.subscribe_logs(capacity, level)

        async def drop_sub() -> None:
            if (live := ref()) is not None:
                await live.unsubscribe_logs()

        fan = _FANOUTS[state] = Fanout(open_sub, drop_sub)
    return fan


_PROCESS_FANOUT: Fanout | None = None


def _process_fanout() -> Fanout:
    """The fan-out of the process stream, made on first use.

    One per process, because :func:`subscribe_process_logs` REPLACES the
    queue that was there and closes it. Two direct subscribers would
    silence each other; two readers of one fan-out do not."""
    global _PROCESS_FANOUT
    if _PROCESS_FANOUT is None:
        _PROCESS_FANOUT = Fanout(subscribe_process_logs, unsubscribe_process_logs)
    return _PROCESS_FANOUT


@contextlib.asynccontextmanager
async def _capture(reader: Reader) -> AsyncIterator[CapturedLogs]:
    """Collect what *reader* gets while the block runs. :meth:`capture` says
    what this promises."""
    out = CapturedLogs(records=[])
    try:
        yield out
    finally:
        # Shielded, as in `logs`: a cancelled block still drains
        # and still unsubscribes.
        with anyio.CancelScope(shield=True):
            out.records.extend(await reader.drain())
            out.dropped = max(out.dropped, await reader.dropped())
            await reader.close()


@contextlib.asynccontextmanager
async def _forward(reader: Reader, callback: Callable[[LogRecord], None]) -> AsyncIterator[None]:
    """Pump *reader* into *callback* while the block runs. :meth:`forward`
    says what this promises."""

    async def pump() -> None:
        while True:
            for record in await reader.next():
                callback(record)

    failure: BaseException | None = None
    try:
        async with anyio.create_task_group() as group:
            group.start_soon(pump)
            try:
                yield
            except anyio.get_cancelled_exc_class():
                # The scope that cancelled owns this; it must pass
                # through the task group, not around it.
                raise
            except BaseException as e:
                failure = e
            finally:
                group.cancel_scope.cancel()
    finally:
        # Shielded, as in `logs`: a cancelled block still hands
        # over its tail and still unsubscribes.
        with anyio.CancelScope(shield=True):
            for record in await reader.drain():
                callback(record)
            await reader.close()
    if failure is not None:
        raise failure


class _Pump:
    """Hands a remote stream's records to *callback* until it meets the
    "finalized" record of *barrier*, which is not a record of the block.

    *seen* keeps every other marker's request: the barrier's marker can
    pass before the caller learns its id, and then the tail is already
    handed over."""

    def __init__(self, it: AsyncIterator[LogBatch], callback: Callable[[LogRecord], None]) -> None:
        self.it = it
        self.callback = callback
        self.barrier: int | None = None
        self.seen: set[int] = set()
        self.reached = False

    async def run(self) -> None:
        async for records, _ in self.it:
            for record in records:
                if record.action() == "finalized":
                    if record.request() == self.barrier:
                        self.reached = True
                        return
                    self.seen.add(record.request())
                self.callback(record)


@contextlib.asynccontextmanager
async def _forward_remote(
    stream: AsyncGenerator[LogBatch],
    callback: Callable[[LogRecord], None],
    finish: Callable[[_Pump, anyio.CancelScope], Awaitable[None]],
) -> AsyncIterator[None]:
    """Pump a remote stream into *callback* while the block runs, then
    let *finish* decide when the tail is in. Errors as :func:`_forward`."""
    it = stream.__aiter__()
    try:
        await anext(it)
        pump = _Pump(it, callback)
        failure: BaseException | None = None
        async with anyio.create_task_group() as group:
            group.start_soon(pump.run)
            try:
                yield
            except anyio.get_cancelled_exc_class():
                group.cancel_scope.cancel()
                raise
            except BaseException as e:
                failure = e
            # After a failure too: its cause is often the last record.
            try:
                await finish(pump, group.cancel_scope)
            except Exception as e:
                failure = failure or e
                group.cancel_scope.cancel()
        if failure is not None:
            raise failure
    finally:
        with anyio.CancelScope(shield=True):
            await stream.aclose()


@runtime_checkable
class AsyncSessionLike(Protocol):
    """What every local async session promises."""

    __slots__ = ()

    def store(self, uri: str | None = None) -> AsyncStore:
        """A store on this session, not yet opened."""
        ...

    def eval(
        self,
        store: AsyncStore,
        settings: dict[str, str] | None = None,
        build_store: AsyncStore | None = None,
        contents: FileContents | None = None,
    ) -> AsyncEvalState:
        """An evaluator bound to *store*, not yet opened."""
        ...

    async def aclose(self) -> None:
        """Release every object this session handed out. Idempotent."""
        ...

    def logs(
        self,
        state: AsyncEvalState,
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> AsyncGenerator[LogBatch]:
        """Records raised on this state's thread, as they arrive."""
        ...

    def capture(
        self,
        state: AsyncEvalState,
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> contextlib.AbstractAsyncContextManager[CapturedLogs]:
        """Collect what this state says while the block runs."""
        ...


class AsyncSession:
    """A scope for local async Nix objects.

    :meth:`store` and :meth:`eval` build wrappers lazily: nothing runs until
    the first call. :meth:`aclose` shuts the evaluators down, each on its
    own thread, then the stores. Stores share the process pool, so
    closing one releases nothing but the wrapper.

    *collect* says whether closing evaluators runs a full garbage
    collection, which releases the store connections they still hold.
    A process that ends or calls ``exec`` after the session passes
    ``False``: the kernel closes the connections. After the evaluation of a
    NixOS system the collection takes 4 s of CPU.
    """

    def __init__(self, store_uri: str | None = None, *, collect: bool = True) -> None:
        self._store_uri = store_uri
        self._collect = collect
        self._stores: set[AsyncStore] = set()
        self._evals: set[AsyncEvalState] = set()
        self._closed = False

    def store(self, uri: str | None = None) -> AsyncStore:
        """Make a store, tracked by this session.

        ``None`` means the session default, and a session with none opens
        the store Nix's ``store`` setting names. The wrapper builds
        lazily, so this never touches Nix.
        """
        store = AsyncStore(uri if uri is not None else self._store_uri)
        self._stores.add(store)
        return store

    def eval(
        self,
        store: AsyncStore,
        settings: dict[str, str] | None = None,
        build_store: Store | AsyncStore | None = None,
        contents: FileContents | None = None,
    ) -> AsyncEvalState:
        """Make an evaluator on a store this session made.

        A foreign store raises :exc:`ValueError`. An evaluator reads its
        store's configuration at build time, so one from another
        session would silently keep the wrong one.
        """
        if store not in self._stores:
            raise ValueError("this store belongs to another session; make the evaluator where the store was made")
        state = AsyncEvalState(store, settings, build_store, contents)
        self._evals.add(state)
        return state

    async def logs(
        self,
        state: AsyncEvalState,
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> AsyncGenerator[LogBatch]:
        """Records raised on this state's thread, as they arrive.

        *capacity* and *level* mean what :meth:`subscribe_logs` says.
        The FIRST batch is empty and says the subscription is
        installed, as on the remote stream: start the work after
        reading it. Every batch after it holds at least one record.

        Any state's records read here, not only one this session
        made. Watching creates no lease, so there is nothing to own.
        Every reader on one state shares one subscription, so a
        :meth:`capture` inside this loop silences nothing. Stopping the
        iteration leaves it, and the last reader out ends it.
        """
        reader = await _fanout(state).join(capacity, level)
        try:
            yield ([], await reader.dropped())
            while True:
                records = await reader.next()
                yield (records, await reader.dropped())
        finally:
            # Shielded: a cancelled consumer is the usual way out of
            # this loop, and anyio re-delivers the cancel at each await
            # here, which would skip the unsubscribe and leak the
            # thread's verbosity (nixidae/nixidae#632).
            with anyio.CancelScope(shield=True):
                await reader.close()

    @contextlib.asynccontextmanager
    async def forward(
        self,
        state: AsyncEvalState,
        callback: Callable[[LogRecord], None],
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> AsyncIterator[None]:
        """Hand each record this state raises to *callback*, while the
        block runs.

        Live, as :meth:`logs` is, and complete, as :meth:`capture` is: when the
        block ends, one last drain hands over what is still queued. A
        consumer of :meth:`logs` cannot have that tail, because a cancelled
        generator yields nothing more, and the record lost is the one
        raised last - often the warning a caller most needs.

        *callback* runs on the event loop, between batches, and must not
        block. An error in the block reaches the caller as itself, not
        wrapped in the task group's :exc:`ExceptionGroup`. That holds for a
        :exc:`SystemExit` too, which a CLI raises from inside the block;
        wrapped, it reaches no ``except SystemExit``.
        """
        async with _forward(await _fanout(state).join(capacity, level), callback):
            yield

    @contextlib.asynccontextmanager
    async def forward_process(
        self,
        callback: Callable[[LogRecord], None],
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> AsyncIterator[None]:
        """:meth:`forward` for the records no evaluator's thread claims: a
        build, a fetch, a download.

        *level* raises the process default while the block runs, as
        :func:`subscribe_process_logs` says. The last reader out unsubscribes,
        which puts the default back.
        """
        async with _forward(await _process_fanout().join(capacity, level), callback):
            yield

    @contextlib.asynccontextmanager
    async def capture(
        self,
        state: AsyncEvalState,
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> AsyncIterator[CapturedLogs]:
        """Collect what this state says while the block runs.

        Subscribing installs synchronously, so everything the block
        raises is already queued when it ends, and one last drain
        collects it: complete, not eventual. The ``finally`` drains on
        the way out however the block ends, and leaves the shared
        subscription, as :meth:`logs` does.
        """
        async with _capture(await _fanout(state).join(capacity, level)) as out:
            yield out

    @contextlib.asynccontextmanager
    async def capture_process(
        self,
        capacity: int = LOG_CAPACITY,
        level: int = LOG_LEVEL,
    ) -> AsyncIterator[CapturedLogs]:
        """:meth:`capture` for the process stream, as :meth:`forward_process` is
        :meth:`forward` for it. A build that fails reports the cause of a
        failed dependency here, not in its own error."""
        async with _capture(await _process_fanout().join(capacity, level)) as out:
            yield out

    async def aclose(self) -> None:
        """Close the evaluators, then the stores, and report together.

        Evaluators go first: a store cannot shut down while an
        evaluator still reads it. Each failure is collected, so the
        first one does not strand the rest. One failure raises alone;
        several raise as an :exc:`ExceptionGroup`. A closed session stays
        closed.
        """
        if self._closed:
            return
        self._closed = True
        errors: list[Exception] = []
        closed_any = bool(self._evals)
        for state in tuple(self._evals):
            try:
                await state.aclose()
            except Exception as exc:
                errors.append(exc)
        self._evals.clear()
        # Without Boehm nothing is finalized, so there is nothing to
        # collect, and `collect_garbage` refuses.
        if self._collect and closed_any and boehm_gc():
            # A closed evaluator's Store is not free yet. A caught
            # evaluation error lives in a finalizable Boehm block whose
            # position holds rootFS, and rootFS mounts the Store, so the
            # Store and its daemon connections outlive the evaluator
            # until a collection finalizes that block - in a small
            # process, possibly never (nixidae/nixidae#696). nixpkgs raises one
            # on every `import nixpkgs { }`. The cost follows the
            # heap: 10 ms after `import nixpkgs { }`, 4 s of CPU after a
            # NixOS system (nixidae/nixidae#2430).
            await collect_garbage()
        for store in tuple(self._stores):
            try:
                await store.aclose()
            except Exception as exc:
                errors.append(exc)
        self._stores.clear()
        if len(errors) == 1:
            raise errors[0]
        if errors:
            raise ExceptionGroup("closing the session failed", errors)

    async def __aenter__(self) -> AsyncSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()


@runtime_checkable
class AsyncRemoteSessionLike(Protocol):
    """What every remote async session promises.

    :meth:`detach`, :meth:`share` and :attr:`token` stay off this protocol: they are
    the lease mechanics of one connection, and a protocol promising
    them would make every future flavour carry leases too.
    """

    __slots__ = ()

    async def store(self, uri: str | None = None) -> AsyncStore:
        """A store on the server, built now."""
        ...

    async def eval(
        self,
        store: AsyncStore,
        settings: dict[str, str] | None = None,
        build_store: AsyncStore | None = None,
        contents: FileContents | None = None,
    ) -> AsyncEvalState:
        """An evaluator on the server, bound to *store*."""
        ...

    async def aclose(self) -> None:
        """Release every handle this session holds. Idempotent."""
        ...

    def logs(
        self,
        state: AsyncEvalState,
        capacity: int = 0,
        level: int | None = None,
    ) -> AsyncGenerator[LogBatch]:
        """Records raised on this state's server thread, as they arrive."""
        ...

    def process_logs(
        self,
        capacity: int = 0,
        level: int | None = None,
    ) -> AsyncGenerator[LogBatch]:
        """Records no subscribed thread claimed, as they arrive."""
        ...

    def capture(
        self,
        state: AsyncEvalState | None = None,
        capacity: int = 0,
        level: int | None = None,
        settle: float = 1.0,
    ) -> contextlib.AbstractAsyncContextManager[CapturedLogs]:
        """Collect what the server says while the block runs."""
        ...

    def capture_process(
        self,
        capacity: int = 0,
        level: int | None = None,
        settle: float = 1.0,
    ) -> contextlib.AbstractAsyncContextManager[CapturedLogs]:
        """Collect what the process stream says while the block runs."""
        ...

    def forward(
        self,
        state: AsyncEvalState,
        callback: Callable[[LogRecord], None],
        capacity: int = 0,
        level: int | None = None,
    ) -> contextlib.AbstractAsyncContextManager[None]:
        """Hand each record this state raises to *callback*."""
        ...

    def forward_process(
        self,
        callback: Callable[[LogRecord], None],
        capacity: int = 0,
        level: int | None = None,
        settle: float = 1.0,
    ) -> contextlib.AbstractAsyncContextManager[None]:
        """Hand each process-stream record to *callback*."""
        ...


class AsyncRemoteSession:
    """A scope onto one connection, and the handles it holds.

    Takes an open, bound client: entering and binding stays with
    :func:`remote.connect`, so this class never owns the ping loop. It
    holds every object it hands out strongly, so no finalizer frees
    a handle behind it; :meth:`aclose` releases evaluators before stores,
    as locally. A handle released twice is skipped, not reported:
    the caller already did that work.

    A swept connection is reported, never repaired. The next call
    raises :exc:`ConnectionExpired`, and re-binding is the caller's call:
    a fresh bind would hand back live-looking objects whose handles
    are gone.
    """

    def __init__(self, client: NixClient, store_uri: str | None = None) -> None:
        if client.token is None:
            raise ValueError("the client is not bound; `await client.bind()` first")
        self._client = client
        self._store_uri = store_uri
        self._stores: set[AsyncStore] = set()
        self._evals: set[AsyncEvalState] = set()
        self._closed = False

    @classmethod
    @contextlib.asynccontextmanager
    async def connect(
        cls,
        server: str | os.PathLike[str] | transport.Dialer,
        claim: str | None = None,
        store_uri: str | None = None,
    ) -> AsyncIterator[AsyncRemoteSession]:
        """Connect, bind (claiming escrow with *claim*), and scope one session.

        *server* is a Unix socket's path, or a dialer from
        :mod:`huggorm.transport` for a server on a pipe.

        *claim* is a token a previous session detached under: the
        server adopts its escrowed leases onto this connection.
        """
        async with connect(server, claim=claim) as client:
            session = cls(client, store_uri)
            try:
                yield session
            finally:
                await session.aclose()

    @property
    def token(self) -> str | None:
        """This connection's identity. Detached leases rest under it."""
        return self._client.token

    async def store(self, uri: str | None = None) -> AsyncStore:
        """Build a store on the server, tracked by this session."""
        chosen = uri if uri is not None else self._store_uri
        proxy = await self._client.acquire(AsyncStore, chosen)
        self._stores.add(proxy)
        return proxy

    async def eval(
        self,
        store: AsyncStore,
        settings: dict[str, str] | None = None,
        build_store: AsyncStore | None = None,
        contents: FileContents | None = None,
    ) -> AsyncEvalState:
        """Build an evaluator on a store this session made.

        A foreign store raises :exc:`ValueError`: the evaluator would pin
        a store this connection tracks elsewhere, and releasing it
        here would pull it out from under its owner. *contents* is the
        server's to pass, so any but None raises :exc:`TypeError`.
        """
        if store not in self._stores:
            raise ValueError("this store belongs to another session; make the evaluator where the store was made")
        proxy = await self._client.acquire(AsyncEvalState, store, settings, build_store, contents)
        self._evals.add(proxy)
        return proxy

    async def detach(self, obj: Any = None, all: bool = False) -> bool:
        """Move leases into escrow under this connection's token.

        The objects outlive this session: a later :meth:`connect` with
        ``claim=self.token`` adopts them. What is detached is untracked
        here, so :meth:`aclose` does not end what detaching saved.
        """
        done = await self._client.detach(obj, all=all)
        if done:
            if all:
                self._evals.clear()
                self._stores.clear()
            elif obj is not None:
                self._evals.discard(obj)
                self._stores.discard(obj)
        return done

    async def share(self, obj: Any, to_token: str, mode: ShareMode = ShareMode.COPY) -> None:
        """Give another live connection a lease on *obj*."""
        await self._client.share(obj, to_token, mode)

    def attach(self, cls: type[T], handle_id: str) -> T:
        """Adopt a live handle onto this connection, tracked here.

        The other half of :meth:`share` and of detach-then-*claim*: a handle
        id passed out of band, or noted before its session closed,
        becomes a usable object here. Naming it makes this connection
        a holder, so the object stays alive. Only session-level
        classes (:class:`AsyncStore`, :class:`AsyncEvalState`) attach here; anything
        else goes through :meth:`client.proxy` directly.
        """
        # Before `proxy`: an object made and dropped releases the handle.
        kind: type[Any] = cls
        if kind is not AsyncStore and kind is not AsyncEvalState:
            raise ValueError(f"only AsyncStore and AsyncEvalState attach to a session, not {cls!r}")
        obj = self._client.proxy(cls, handle_id)
        if isinstance(obj, AsyncStore):
            self._stores.add(obj)
        elif isinstance(obj, AsyncEvalState):
            self._evals.add(obj)
        return obj

    async def _release(self, obj: Any) -> None:
        backend = obj._backend
        if isinstance(backend, Remote) and backend.handle_id is None:
            return
        await obj.aclose()

    async def logs(
        self,
        state: AsyncEvalState,
        capacity: int = 0,
        level: int | None = None,
    ) -> AsyncGenerator[LogBatch]:
        """Records raised on this state's server thread, as they arrive.

        Passes :meth:`client.logs` through unchanged: batches, :attr:`dropped`
        and the empty first batch mean what they mean there. That
        first batch is empty, and it says the subscription is
        installed - start the work after reading it.
        """
        async for batch in self._client.logs(state, capacity, level):
            yield batch

    async def process_logs(
        self,
        capacity: int = 0,
        level: int | None = None,
    ) -> AsyncGenerator[LogBatch]:
        """Records no subscribed thread claimed, as they arrive.

        Passes :meth:`client.process_logs` through: fetcher threads, file
        transfers and builds. Read both streams to see everything,
        and neither repeats the other.
        """
        async for batch in self._client.process_logs(capacity, level):
            yield batch

    @contextlib.asynccontextmanager
    async def capture(
        self,
        state: AsyncEvalState | None = None,
        capacity: int = 0,
        level: int | None = None,
        settle: float = 1.0,
    ) -> AsyncIterator[CapturedLogs]:
        """Collect what the server says while the block runs.

        Opens the stream and reads the empty first batch, so the
        subscription is installed before the block starts.

        A state's capture is COMPLETE. When the block ends, a barrier
        call on the state's thread answers a request id, and the
        capture reads until that request's "finalized" record, which
        the thread queued after everything it raised before. *settle*
        plays no part.

        ``state=None`` captures the process stream, which has no such
        order: its records come from threads no call owns. It reads
        for *settle* seconds after the block, and a record later than
        that is not in :attr:`records`.

        Nothing reads during the block. The server holds the records
        meanwhile, and :attr:`dropped` counts what its bound refused - so
        raise *capacity* for chatty work, and stream :meth:`logs` for a
        tail with no end.
        """
        stream = (
            self._client.logs(state, capacity, level)
            if state is not None
            else self._client.process_logs(capacity, level)
        )
        it = stream.__aiter__()
        await anext(it)
        out = CapturedLogs(records=[])

        def take(records: list[LogRecord], dropped: int) -> None:
            out.records.extend(records)
            out.dropped = max(out.dropped, dropped)

        try:
            yield out
            if state is None:
                with anyio.move_on_after(settle):
                    async for records, dropped in it:
                        take(records, dropped)
                return
            barrier = await self._client.logs_barrier(state)
            async for records, dropped in it:
                for at, record in enumerate(records):
                    if record.action() == "finalized" and record.request() == barrier:
                        take(records[:at], dropped)
                        return
                take(records, dropped)
            raise RuntimeError("the log stream ended before the barrier's marker arrived")
        finally:
            await stream.aclose()

    @contextlib.asynccontextmanager
    async def capture_process(
        self,
        capacity: int = 0,
        level: int | None = None,
        settle: float = 1.0,
    ) -> AsyncIterator[CapturedLogs]:
        """``capture(None, ...)``, by the local session's name."""
        async with self.capture(None, capacity, level, settle) as out:
            yield out

    @contextlib.asynccontextmanager
    async def forward(
        self,
        state: AsyncEvalState,
        callback: Callable[[LogRecord], None],
        capacity: int = 0,
        level: int | None = None,
    ) -> AsyncIterator[None]:
        """Hand each record this state raises to *callback*, while the
        block runs, and the tail after it: complete, as :meth:`capture` is,
        through the same barrier. Errors as the local :meth:`forward`.

        "finalized" markers pass through, as they do locally. The
        barrier's own marker passes too when it arrives before the
        barrier call answers."""

        async def finish(pump: _Pump, scope: anyio.CancelScope) -> None:
            pump.barrier = await self._client.logs_barrier(state)
            if pump.barrier in pump.seen:
                scope.cancel()

        async with _forward_remote(self._client.logs(state, capacity, level), callback, finish):
            yield

    @contextlib.asynccontextmanager
    async def forward_process(
        self,
        callback: Callable[[LogRecord], None],
        capacity: int = 0,
        level: int | None = None,
        settle: float = 1.0,
    ) -> AsyncIterator[None]:
        """:meth:`forward` for the process stream. It has no barrier, so the
        tail is what arrives within *settle* seconds of the block."""

        async def finish(_pump: _Pump, scope: anyio.CancelScope) -> None:
            await anyio.sleep(settle)
            scope.cancel()

        async with _forward_remote(self._client.process_logs(capacity, level), callback, finish):
            yield

    async def aclose(self) -> None:
        """Release the evaluators, then the stores, and report together.

        Detached objects are untracked, so this never touches them.
        A swept connection reports nothing: every release fails when
        the server already forgot the connection, and the handles are
        gone either way, which is the outcome this wanted. One failure
        on a live connection raises alone; several raise as an
        :exc:`ExceptionGroup`.
        """
        if self._closed:
            return
        self._closed = True
        errors: list[Exception] = []
        for state in tuple(self._evals):
            try:
                await self._release(state)
            except Exception as exc:
                errors.append(exc)
        self._evals.clear()
        for store in tuple(self._stores):
            try:
                await self._release(store)
            except Exception as exc:
                errors.append(exc)
        self._stores.clear()
        if errors and await self._client.alive():
            if len(errors) == 1:
                raise errors[0]
            raise ExceptionGroup("closing the session failed", errors)
        if errors:
            logger.warning("closing a swept connection; %d release(s) dropped", len(errors))
