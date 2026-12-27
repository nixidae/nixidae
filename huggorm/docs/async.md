# Async, threads and processes

Each class has an async form with the same methods: `AsyncStore`, `AsyncEvalState`,
`AsyncValue`. The blocking work runs on a thread, and your event loop goes on.

An `AsyncSession` makes the objects, and closes them at the end of the block:

```{literalinclude} evaluate/session.py
:language: python
```

## Which thread does the work

| object | runs on |
| --- | --- |
| a store | a pool of threads. Calls run at the same time, four by default |
| an evaluator, and each value that it made | one thread, which belongs to that evaluator |

So two calls to one evaluator run one after the other. For two evaluations at the same
time, make two evaluators.

A value works only with the evaluator that made it. The async classes refuse a value
from another one with a `TypeError`: `AsyncValue belongs to another EvalState`. The sync
classes do not check, and then a wrong answer comes back with no error. Data does not have this rule: a string, a number, the result of `to_json`, a
`StorePath` and a `PathInfo` go anywhere.

`huggorm.set_pool_size(16)` allows more store calls at once. Call it before the first
call.

## What to close

`aclose` on an evaluator ends its thread, and lets go of every value it made. The
values do not work after that. `aclose` on a store lets go of the store. The pool of
threads stays for the other stores.

An `AsyncSession` closes the evaluators first, then the stores. Without a session, close
each object yourself.

The sync classes have no `aclose`: Python frees them. If you use them from more than one
thread, read [Threads and the garbage collector](threads.md).

## Run it on a server

The same protocol, in another process on this machine. The server
listens on a Unix socket, and only its own uid may connect.

    server:  await huggorm.serve("/run/user/1000/huggorm.sock")

    client:  async with huggorm.connect("/run/user/1000/huggorm.sock") as client:
                 store = await client.acquire(huggorm.AsyncStore, "auto")
                 path = await store.add_to_store("hello", b"hello\n")

`acquire` takes the class and returns that type. `store` is an
`AsyncStore`, the class the in-process API gives, and its calls go to
the server. So code written against `AsyncStore` runs either way:

    async def total_size(store: huggorm.AsyncStore, path) -> int:
        info = await store.query_path_info(path)
        return info.nar_size()

Values come back as real local objects - a `PathInfo` is a copy of
what the store said, not a handle - so reading its fields costs no
round trip. A `Store` is a proxy: it is a connection, and identity
matters.

If the server sweeps your connection for being silent, the next call
raises `huggorm.ConnectionExpired` rather than failing later as an
unknown handle. Recovery is a fresh `connect()` and re-acquiring what
you held.

A client has at most 1024 calls open on one connection, and the next
ones wait. A client with `experimental_callbacks=True` does not wait, and
the server ends its connection at more than 4096.

The server can also listen on SSH itself, for clients on other hosts.
Every key in the file of keys may log in:

    python -m huggorm.server --ssh-listen 0.0.0.0:4000 \
        --ssh-host-key ./host_key --ssh-authorized-keys ./authorized_keys

    client:  import asyncssh
             import huggorm.ssh

             async with asyncssh.connect("host", port=4000) as link:
                 async with huggorm.connect(huggorm.ssh.sessions(link)) as client:
                     ...

A key gives its owner the rights of the server's user: to read that
user's files through an evaluation, and to use the store as that user.
Add only the keys of people you trust with that.

One key holds at most 128 SSH connections open at the same time, and at
most 128 huggorm sessions over all of them, so one client cannot use up
the server that all of them share. `--ssh-connection-limit` sets both
numbers. This needs the `ssh` extra,
and the same huggorm build on both hosts.

## Run it in a worker process

A worker is a server for one session. huggorm starts it, connects,
and stops it when the block ends. An evaluator that uses all memory then ends the
worker, and not your program.

```{literalinclude} evaluate/worker.py
:language: python
```

`huggorm.ServerOptions` sets the worker up: Nix settings, nix.conf,
an overlay store in a user namespace, the sweep TTL. `via` selects
how the worker starts:

    options = huggorm.ServerOptions(settings={"cores": "4"}, load_config=True)
    async with huggorm.worker(options, via=huggorm.Multiprocessing()) as session:
        ...

- `Stdio()` is the default. It starts a new interpreter on a pipe
  pair, in about 0.2 s, and needs no setup.
- `Multiprocessing()` forks a forkserver that has the server imported
  already, in about 20 ms. Use it when the program starts workers
  often. It is not free: call `huggorm.start_forkserver()` early,
  before the program starts threads. Otherwise the first worker pays
  the full start.
- `UnixSocket()` starts a server on a socket. A client can reconnect
  to it.
- `huggorm.ssh.Ssh("host")` starts the worker on another host. It
  needs the `ssh` extra and the same huggorm build on that host.
  Import `huggorm.ssh` first: `import huggorm` does not load it.

`ServerOptions(overlay=huggorm.TEMPORARY)` gives the worker overlay
layers of its own, in the temporary directory of this host. With an
overlay, `session.store()` opens the overlay store. The layers go when
the worker ends, also when a process is killed. If no process removes
them, the next temporary worker does.

`huggorm.attach(path)` connects to a server that something else
started. `huggorm.spawn` and `huggorm.ssh` hold the lower layer, for
a caller that manages the process or the connection itself.
