# Record a terminal session

The recordings of these pages are in `docs/recordings/`. A *scenario* is a function in
`record.py` that types into a terminal and waits for what it prints. The functions that it
calls are in `nix/shared/pymux_recording.py`, which modiff and dinix use too.
[pymux](https://github.com/Lillecarl/pyterm) plays it, and writes an
[asciicast](https://docs.asciinema.org/manual/asciicast/v3/). Record a scenario again when
the output of its command changes.

You need pymux on your `PATH`. From the root of the repository:

```console
$ cd docs/recordings
$ nix-shell --run 'python3 record.py build'
```

With no name, `record.py` records every scenario.

- `shell.nix` has the other tools, with pynix from the working tree.
- It gives the session an empty home directory and a store of its own, and removes both
  at the end. So the recording has no name, prompt or builder of your machine. An
  asciicast is text: read it before you commit it.
- The `search` scenario makes the index of nixpkgs before it records. That takes some
  minutes.
- pymux types at the pace of a person, with the same rhythm in each run. `hold` keeps a
  screen up for a reader.

Show a recording beside the text of its feature:

````markdown
```{recording} ../recordings/build.cast
:poster: 20

Four builds appear as a tree.
```
````

`poster` is the second whose screen shows before the reader starts the recording. The text
says what happens, for a reader who does not play it.
