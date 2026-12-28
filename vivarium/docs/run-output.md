# What a run leaves behind

A run by hand writes this directory to `--out`, and a check to its
[`.attempt`](#a-failed-check-keeps-its-run). The check itself links the
evidence from there: `log`, `events.jsonl`, `console/`, `phases.json`,
`junit.xml`, `report.json`, `artifacts/`, and the whole run as `attempt`.

```
run.json        how to reach the run: CLI, socket, commands, pid, the test
                (name, guests, phases, spec), the origin (written first)
run.log         `vivarium run --until-pause` and `vivarium up` only: the
                run's own output
access.json     each guest's ssh address and forwards, as the runner
                settled them (written before the first guest boots)
ssh_config      `ssh -F <out>/ssh_config <guest>`
access/         the run's ssh key (`ssh_key`), and what phases wrote for the
                host (`vms.access`), such as a
                kubeconfig; mode 0700, and emptied when the guests go down
build.jsonl     `vivarium run` only: each Nix log record of the evaluation
                and the build, build log lines included; `failed` last
                when there is no run
status          0 for a pass, 8 for a run past its limit, else 1
log             everything, readable, never filtered
events.jsonl    everything, one JSON object per line
console/        one file per guest, its own output
phases.json     each phase's state, the error of a failed one, and the reason
                of one that ended with `vms.skip`
junit.xml       for CI
report.json     where the time went
artifacts/      what the guests wrote to /artifacts
pcap/           the frames of each captured segment
run.lock        held while the run is live
state.json      a named environment only: what its phases keep across runs
disks/          a named environment only: what its guests keep across runs
```

An event in `events.jsonl` carries its guest, its phase and its seconds as
fields, so `jq` answers questions about it:

```console
$ jq -r 'select(.kind=="rpc") | "\(.phase)\t\(.seconds)\t\(.text)"' out/events.jsonl
boot      0.147  system_state
cluster   0.009  exit 1
```

The run appends to it as it goes, so a run you killed has everything up to
that moment. [Find out what went wrong](guides/run-a-test.md#find-out-what-went-wrong)
has more queries, and `vivarium logs` reads the same file.

## A failed check keeps its run

A test derivation never holds a failed run: it fails. The run is in
`<test>.attempt`, which never fails:

```console
$ ls "$(nix eval --raw --file . mine.attempt)"
```

## Exit statuses

`vivarium`, the driver, `ctl` and `monitor` use one table:

| Exit | Meaning |
| --- | --- |
| 0 | The run passed, or `ctl` did what it asked. |
| 1 | The run failed, or what `ctl` asked for ran and failed: an `exec` that raised, a `pytest` with a failed case. |
| 2 | The run stopped without a verdict: it crashed, or the evaluation, build or spec failed. A command line the program refuses also exits 2. |
| 3 | No run: none started within `--wait`, none listens on the socket, or the stream ended before a verdict. |
| 4 | The run is paused. |
| 5 | `ctl stop` stopped the run. |
| 6 | An environment (`up`, `--hold`) is ready. |
| 7 | The run refused the request: the wrong time for it, or a phase, guest or segment it does not have. |
| 8 | The run used its [limit](guides/run-a-test.md#limit-the-whole-run). |
