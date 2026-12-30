# Drive guests from plain pytest

A `pytest` that you run yourself can boot guests for its tests. When the
test is a `mkTest` already, a [pytest phase](write-phases.md#use-pytest-for-a-phase)
is simpler.

`pytest` in a shell with `packages.vivarium-eval.env` on PATH loads
vivarium's pytest plugin. A test names a `mkTest` attribute of the file
in `vivarium_file`, and gets its guests as fixtures
(`examples/pytest-host`):

```ini
# pytest.ini
[pytest]
vivarium_file = machines.nix
```

```python
@pytest.mark.vivarium("pair")              # scope="class" by default
class TestPair:
    async def test_reach(self, vms):
        await vms["a"].net.ping("192.168.99.3")

@pytest.mark.vivarium("one", scope="function")
async def test_fresh(vm):                  # the run's only guest
    assert await vm.get("uplink_ip") == "10.0.2.15"
```

- The scope is pytest's: `function`, `class`, `module` or `session`. The
  plugin runs `vivarium up <attr> --file <vivarium_file>` for the first
  test of a scope, and `vivarium down` after its last.
- Each guest is a `vivarium.remote.RemoteMachine`. Each of its methods is a
  coroutine, and one round trip to the run's `machines.sock`, beside its control socket. It has
  the `Machine` methods for commands (`succeed`, `execute`), waits
  (`wait_until_succeeds`), the screen input and the gestures of `touch`, and all of `mouse`, `motion`, `battery`, `units`,
  `files` and `net`. The calls that stop or reboot a guest (`reboot`, `power_off`, `crash`), change its
  network (`link`, `open_inbound`) or read its screen (`screenshot`, `shot`, `wait`,
  `click_text`, `touch.tap_text`) are not there, and neither are `touch.hand`, `processes` and
  `system_state`. A method that is not there raises
  `AttributeError` and says so. A list arrives as a tuple. `await
  vm.get("uplink_ip")` reads an attribute or property, and `vm.uplink_ip`
  raises an error that says so. `until` and `never` run their check in the
  test. `vms` is a plain dict, so it has no `vms.until`.
- A test that uses `vms` or `vm` is `async def`. A test marked `vivarium`
  runs on the plugin's loop, where its guests are, and so do its async
  fixtures: a fixture may take `vm` and await on it, and a task group it
  holds across `yield` lives until its teardown. A contextvar a fixture
  sets does not reach the test. Do not add `@pytest.mark.anyio` to such a
  test: the plugin refuses it, as anyio's loop cannot reach the guests.
- `guest=` runs the test itself in that guest, fixtures and all, as
  root on the guest's kernel; sync or async, as any test:

  ```python
  pytestmark = pytest.mark.vivarium("one", guest="vm", scope="module")

  def test_as_root():
      assert os.getuid() == 0
  ```

  Every such test of one scope runs in one pytest in the guest, so a
  class or module fixture is made once. The guest gets this Python in
  its store view and a copy of the project at the same path, so imports
  and `__file__` match the host's. The host reports each test as its
  own, as it ends, and `-x` stops the guest too. A test that cannot
  import in the guest fails with the guest's collection error. Output
  pytest does not capture goes to `/artifacts/pytest/worker-*.log`.
  `vivarium closure` gives the dev shell's Python closure, so the
  `vivarium` CLI must be on PATH. With pytest-cov (`--cov`), the guest
  measures its tests the same way and pytest-cov's report includes
  them.
- `template=` takes the test's guest from a pool of the `mkTest`'s
  `templates.<name>`, not from its nodes. The run keeps booted spares
  (`--vivarium-spares`, one by default), so the test waits for no boot
  while a spare is ready. After the scope the guest is terminated: the
  next test gets a fresh one. With `dirty=True` a scope takes a guest an
  earlier `dirty=True` scope gave back, and gives it back after: tests
  that want isolation from the host but not a pristine guest share one.
  `vm` and `vms["<template>"]` are the guest; `guest="<template>"` runs
  the test inside it. Every pooled test of one `attr` shares one run, up
  until pytest ends. Under pytest-xdist the workers share that run too,
  so a dirty guest one worker gives back serves the next dirty test on
  any worker. A dirty test with `guest=` reuses the guest's pytest from
  the scope before: fixtures end with their scope, module state stays.

  ```python
  @pytest.mark.vivarium("boxes", template="box", scope="function", dirty=True)
  async def test_shared(vm):
      await vm.succeed("touch /root/seen")
  ```
- The runs are in `.vivarium/pytest/`, one `--out` each: `vivarium ctl`
  and the MCP server reach them as any run.
- `--vivarium-keep` leaves each run up, at `.vivarium/pytest/<attr>`, and
  the next `pytest` takes it as it is: no evaluation, no boot. One run
  per attribute then serves every scope. `vivarium down --out
  .vivarium/pytest/<attr>` ends it; do that after the machines change.
- pytest itself runs as you. Only the run is in vivarium's namespace.
- The plugin is `vivarium.pytest_host`, in the runner's own package. The
  `env` above adds the `vivarium` CLI, which evaluates `vivarium_file`.

The same suite as a sandboxed check, with every run built ahead:

```nix
checks.guests = vivarium.lib.pytestCheck {
  name = "guests";
  src = ./tests;                                  # where pytest runs
  runs = import ./tests/machines.nix { };         # each attribute a mkTest
};
```

In the sandbox nothing evaluates: the plugin starts each run from its
built `.up`, which `pytestCheck` names in `VIVARIUM_RUNS`. As with a
`mkTest`, `.attempt` keeps `log`, `junit.xml` and each run's `--out`
under `runs/`. `checks.pytest-host` is `examples/pytest-host` this way.
