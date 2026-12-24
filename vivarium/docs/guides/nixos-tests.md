# Run a nixos-test

`fromNixosTest` runs a test that was written for nixpkgs' `nixosTest`. It
takes the path of the test's file, or the test as an attribute set:

```{literalinclude} nixos-tests/simple-vm.nix
:language: nix
```

```console
$ nix build --file simple-vm.nix --print-build-logs
$ nix run --file simple-vm.nix driverDebug -- --out ./out
```

The result is an ordinary [`mkTest`](run-a-test.md) run, with every
attribute of one. `testScript` runs as one phase, named `test`, after
`boot`. It is synchronous Python, as in nixpkgs, and it sees the
`nixosTest` names: each guest, `machines`, `start_all`, `subtest`, `retry`,
`log` and `t`.

## What it maps

| In the test | Here |
| --- | --- |
| `nodes`, `containers` | Guests. A container is a guest on the `container` backend. |
| `defaults`, `nodeDefaults`, `containerDefaults` | Modules of every guest, of each node, of each container. |
| `virtualisation.memorySize`, `.cores`, `.diskSize` | `vivarium.memory`, `.cpus`, `.diskSize`. |
| `virtualisation.additionalPaths` | Paths that are valid in the guest's Nix database. |
| `virtualisation.resolution` | The size of the screen. |
| `testScript`, a string or a function of the nodes | The phase. The store paths it names are in each guest. |
| `extraPythonPackages` | Packages that the script imports. |
| `enableOCR`, or a script that calls a screen method | QEMU guests with a [screen](write-phases.md#use-a-guests-screen). |

## What is different

- **Every guest is on one network**, vlan 1, at `192.168.1.<n>`.
- **A node sets only the `virtualisation` options of the table**, and
  `virtualisation.qemu.options`, which has no effect. Another option of
  nixpkgs' `qemu-vm.nix`, such as `virtualisation.vlans` or
  `virtualisation.emptyDiskImages`, fails the evaluation with `The option does
  not exist`.
- **Other names of the test have no effect:** `meta`, `sshBackdoor`,
  `globalTimeout` and the rest.
- **The guests boot before the script.** `start_all`, `start` and `join_all`
  do nothing.
- **A guest has a different kernel.** A test with no screen boots under
  User-Mode Linux: no KVM inside, no block device beside its root disk.
  `.qemu` runs the same test in virtual machines.
- **A function `testScript` needs `enableOCR`** for a screen. vivarium reads a
  string for its screen calls, and cannot read a function.

A call with no equivalent raises an error that names it. These have none:

- `create_machine` and `polling_condition`;
- `reboot`, `switch_root`, `forward_port` and `block`/`unblock`;
- `copy_from_host`, `copy_from_vm` and `copy_from_machine`: write to
  `/artifacts` in the guest, which is a directory of the host;
- `get_tty_text` and `wait_until_tty_matches`;
- `send_monitor_command` and the other calls to QEMU's monitor, and
  `send_console`.

## Move it to `mkTest`

Move a test when you want more than one phase, or async waits:

1. Give each node to `nodes`, and put the guests that talk to each other on a
   [segment](networks.md).
2. Split `testScript` into files with `async def test(vms)`, and put `await`
   before each call.
3. Read `.stdout` from what `succeed` returns: it is a result with the exit
   status, not a string.
4. Replace the calls that have another name:

| `nixosTest` | `Machine` |
| --- | --- |
| `wait_for_open_port(80)` | `wait_for_port(80)`, which looks at the guest's sockets and connects to nothing |
| `start_job("web")`, `systemctl("start web")` | `start_unit("web")`, then `wait_for_unit("web")` |
| `stop_job("web")` | `stop_unit("web")`, which returns before the unit has stopped |
| `get_unit_info("web")` | `unit_info("web")` |
| `wait_for_file(path)` | `until`, with a check that returns `True` when `exists(path)` does, and else `None` |
| `copy_from_host(source, target)` | `write_bytes(target, Path(source).read_bytes())`, for one file and not a directory |

`succeed` and `fail` take one command. Their second argument is the timeout, so
`succeed("a", "b")` becomes two calls. A nixos-test runs each command with
`set -euo pipefail`, and `Machine` does not. Write it in a command that needs it.
A wait ends after 120 seconds by default, not 900.

`wait_for_unit` also differs. In a nixos-test, a unit that is inactive and has no
job fails at once. `Machine.wait_for_unit` waits for it until the timeout. So
start a `Type=oneshot` service with `succeed("systemctl start web")`, which
returns when the service has ended.
[](write-phases.md) shows the methods.
