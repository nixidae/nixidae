# Python API

A phase script imports these from `vivarium_runner`. `vms` is a `Machines`,
and each guest in it is a `Machine`.

| To | Use |
| --- | --- |
| run a command | {meth}`~vivarium_runner.Machine.succeed`, {meth}`~vivarium_runner.Machine.fail`, {meth}`~vivarium_runner.Machine.execute` |
| wait | {meth}`~vivarium_runner.Machine.wait_for_unit`, {meth}`~vivarium_runner.Machine.wait_for_port`, {meth}`~vivarium_runner.Machine.wait_until_succeeds`, {meth}`~vivarium_runner.Machine.until`, {meth}`~vivarium_runner.Machine.never` |
| read and write files | {meth}`~vivarium_runner.Machine.exists`, {meth}`~vivarium_runner.Machine.read_text`, {meth}`~vivarium_runner.Machine.write_text`, {meth}`~vivarium_runner.Machine.read_bytes`, {meth}`~vivarium_runner.Machine.write_bytes` |
| read systemd and the journal | {meth}`~vivarium_runner.Machine.unit_state`, {meth}`~vivarium_runner.Machine.unit_info`, {meth}`~vivarium_runner.Machine.list_units`, {meth}`~vivarium_runner.Machine.main_pid`, {meth}`~vivarium_runner.Machine.journal` |
| see processes and ports | {meth}`~vivarium_runner.Machine.processes`, {meth}`~vivarium_runner.Machine.count_processes`, {meth}`~vivarium_runner.Machine.listening` |
| start, stop, restart, reload or signal a unit | {meth}`~vivarium_runner.Machine.start_unit`, {meth}`~vivarium_runner.Machine.stop_unit`, {meth}`~vivarium_runner.Machine.restart_unit`, {meth}`~vivarium_runner.Machine.reload_unit`, {meth}`~vivarium_runner.Machine.kill_unit`, {meth}`~vivarium_runner.Machine.daemon_reload` |
| switch or stop the guest | {meth}`~vivarium_runner.Machine.switch_to`, {meth}`~vivarium_runner.Machine.crash`, {meth}`~vivarium_runner.Machine.exited` |
| change the network | {meth}`~vivarium_runner.Machine.link`, {meth}`~vivarium_runner.Machines.segment`, {meth}`~vivarium_runner.Machine.open_inbound` |
| use the screen | {meth}`~vivarium_runner.Machine.wait_for_text`, {meth}`~vivarium_runner.Machine.click_text`, {meth}`~vivarium_runner.Machine.screenshot` |
| add a guest while the run goes | {meth}`~vivarium_runner.Machines.launch` |

## Machines

```{eval-rst}
.. autoclass:: vivarium_runner.Machines()
   :members:
   :exclude-members: view, cloud, launcher, exports
```

## Machine

```{eval-rst}
.. autoclass:: vivarium_runner.Machine()
   :members:
   :exclude-members: start, shutdown, resolve_forward, route_through, leave_router, switch_inbound, close_claims, relay, kept, claims, service, routed, behind, declared, egress_control, egress_relay, forward, on_inbound, lan_fds
```

## What the methods return and take

```{eval-rst}
.. autoclass:: vivarium_runner.control.CommandResult
   :members:

.. autoclass:: vivarium_runner.Interface
   :members: name, segment, addresses, mac, mtu

.. autoclass:: vivarium_runner.SystemState
   :members:

.. autoclass:: vivarium_runner.UnitInfo
   :members:

.. autoclass:: vivarium_runner.ProcessInfo
   :members:

.. autoclass:: vivarium_runner.Lan
   :members: cut, restore, capture, end_capture, is_hub

.. autoclass:: vivarium_runner.LinkControl
   :members: set, reset

.. autoclass:: vivarium_runner.Link
   :members:

.. autoclass:: vivarium_runner.Direction
   :members:
```

## Errors

```{eval-rst}
.. autoexception:: vivarium_runner.MachineError

.. autoexception:: vivarium_runner.GuestTimeout
```

## Kubernetes

`vivarium.recipes.kubernetes` puts `vivarium_k8s` in the run's Python. See
[](guides/clusters.md).

```{eval-rst}
.. autofunction:: vivarium_k8s.bring_up

.. autofunction:: vivarium_k8s.cluster

.. autofunction:: vivarium_k8s.apply_all

.. autofunction:: vivarium_k8s.apply

.. autofunction:: vivarium_k8s.delete

.. autofunction:: vivarium_k8s.find

.. autofunction:: vivarium_k8s.listed

.. autofunction:: vivarium_k8s.raw

.. autofunction:: vivarium_k8s.run_in

.. autofunction:: vivarium_k8s.logs

.. autofunction:: vivarium_k8s.wait_for_pod

.. autofunction:: vivarium_k8s.wait_for_pods

.. autofunction:: vivarium_k8s.wait_for_condition

.. autofunction:: vivarium_k8s.wait_rolled_out

.. autofunction:: vivarium_k8s.until

.. autofunction:: vivarium_k8s.drain

.. autofunction:: vivarium_k8s.load_images

.. autofunction:: vivarium_k8s.add_node

.. autofunction:: vivarium_k8s.remove_node
```
