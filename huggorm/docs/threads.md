# Threads and the garbage collector

Nix frees the values of an evaluation with the Boehm garbage collector. The `nix`
command uses one evaluator on one thread, and then it ends. A program with huggorm can
hold many evaluators on many threads for days, so huggorm has rules that `nix` does not
need. You follow most of them without knowing. This page says what they are, for a
program that starts its own threads and for a change to huggorm.

## What a program must do

- **Import huggorm on a thread that lives as long as the process.** The collector
  starts on that thread, and scans its stack at every collection. The main thread is
  the usual choice. `huggorm.collector_owner_thread()` gives its kernel id.
- **Import before a fork, evaluate after it.** The import starts no thread. The first
  evaluator starts the marker threads of the collector, and a child process does not
  inherit threads.
- **Call from any thread.** huggorm registers a thread with the collector before the
  thread touches a value, and removes it when the thread ends.
- **Close a session.** An evaluation holds memory until its values are gone.
  `huggorm.release_memory()` gives the free memory back to the system, for a
  process that then waits.

A build of Nix without the collector (`-Dgc=disabled`) frees nothing.
`huggorm.boehm_gc()` says which one you have.

## What a change to huggorm must keep

The rules are in `huggorm_decl/cpp/gc.hpp`, and the last one in `cpp/eval.hpp`, with a
comment on each. In short:

| rule | what happens without it |
| --- | --- |
| The thread that calls `GC_INIT` never ends. | The collector signals a dead thread: a crash, or an abort after many tries. |
| Every thread that touches a value is registered. | A collection that starts there aborts the process. One that starts elsewhere does not scan that stack, and frees live values with no error. |
| A registered thread is removed before it ends. | The next collection waits for an answer that never comes, and aborts. |
| `nix::initGC` runs once, under a lock. | Its own guard is a plain `bool`, so two threads can both enter it. |
| The settings of `initGC` come before `GC_INIT`. | The collector forgets which offsets are valid. Nix keeps a tag in the low bits of a pointer, so live values look dead. |
| A pointer to a Nix value in a C++ object of Python is a root. | The collector does not scan the heap of Python, and frees the value. |

## How to look for a fault

A value that the collector freed too early shows up later, as a value of the wrong type
or a crash in unrelated code. Most tools cannot see it:

- **AddressSanitizer** needs a libexpr without the collector, so it finds no fault of the
  collector at all.
- **ThreadSanitizer** finds data races. The collector stops every thread before it marks,
  so there is no race to see.
- **gdb** changes the timing of threads, and the fault goes away. Read a core dump
  with `coredumpctl` instead.

A test with a yes or no answer is better than a failure rate. `test_threads.py`,
`test_root_release.py` and `test_collection_residue.py` work that way. `GC_DONT_GC=1`
turns collection off: a
fault that stays is not a fault of the collector.
