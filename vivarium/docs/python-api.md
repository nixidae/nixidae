# Python API

A phase script imports these from `vivarium_runner`. `vms` is a `Machines`,
and each guest in it is a `Machine`.

| To | Use |
| --- | --- |
| run a command | {meth}`~vivarium_runner.Machine.succeed`, {meth}`~vivarium_runner.Machine.fail`, {meth}`~vivarium_runner.Machine.execute` |
| wait | {meth}`~vivarium_runner.Units.wait`, {meth}`~vivarium_runner.Net.wait_listening`, {meth}`~vivarium_runner.Net.wait_http`, {meth}`~vivarium_runner.Files.wait`, {meth}`~vivarium_runner.Machine.wait_until_succeeds`, {meth}`~vivarium_runner.Machine.until`, {meth}`~vivarium_runner.Machine.never` |
| work with services and the journal | `vm.units`: {class}`~vivarium_runner.Units` |
| work with files, directories and mounts | `vm.files`: {class}`~vivarium_runner.Files` |
| look at addresses, routes, ports and names, ping, and make HTTP requests | `vm.net`: {class}`~vivarium_runner.Net` |
| look at processes and signal them | `vm.proc`: {class}`~vivarium_runner.Proc` |
| switch, reboot or stop the guest | {meth}`~vivarium_runner.Machine.switch_to`, {meth}`~vivarium_runner.Machine.reboot`, {meth}`~vivarium_runner.Machine.power_off`, {meth}`~vivarium_runner.Machine.crash`, {meth}`~vivarium_runner.Machine.exited` |
| change the network | {meth}`~vivarium_runner.Machine.link`, {meth}`~vivarium_runner.Machines.segment`, {meth}`~vivarium_runner.Machine.open_inbound` |
| measure memory, drop caches, shrink the guest | `vm.memory`: {class}`~vivarium_runner.Memory` |
| read the screen, type and point | `vm.screen`: {class}`~vivarium_runner.Screen` |
| tap, swipe and pinch on a touchscreen | `vm.touch`: {class}`~vivarium_runner.Touch` |
| move a mouse by a distance | `vm.mouse`: {class}`~vivarium_runner.Mouse` |
| turn a phone on its side, hold it to an ear | `vm.motion`: {class}`~vivarium_runner.Motion` |
| drain or charge a battery | `vm.battery`: {class}`~vivarium_runner.Battery` |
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
   :exclude-members: start, shutdown, resolve_forward, route_through, leave_router, switch_inbound, close_claims, relay, kept, claims, service, routed, behind, declared, egress_control, egress_relay, forward, on_inbound, lan_fds, ask, require_agent, controls, rundir, guest_pid
```

## Guest functions

They are in groups, by what they are about. The guest's agent answers, or the
hypervisor, so a phase parses no command output.

```{eval-rst}
.. autoclass:: vivarium_runner.Units()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Files()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Net()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Proc()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Memory()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Screen()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Shot()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.View()
   :members:

.. autoclass:: vivarium_runner.Touch()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Mouse()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Motion()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Battery()
   :members:
   :exclude-members: vm

.. autoclass:: vivarium_runner.Charger()
   :members:
   :undoc-members:

.. autoclass:: vivarium_runner.Position()
   :members:
   :undoc-members:

.. autoclass:: vivarium_runner.Hand()
   :members:
   :exclude-members: vm, panel, size, down
```

## What the methods return and take

```{eval-rst}
.. autoclass:: vivarium_runner.FileInfo
   :members:

.. autoclass:: vivarium_runner.FileKind
   :members:

.. autoclass:: vivarium_runner.MountInfo
   :members:

.. autoclass:: vivarium_runner.DeviceInfo
   :members:

.. autoclass:: vivarium_runner.AddressInfo
   :members:

.. autoclass:: vivarium_runner.RouteInfo
   :members:

.. autoclass:: vivarium_runner.Nexthop
   :members:

.. autoclass:: vivarium_runner.PingInfo
   :members:

.. autoclass:: vivarium_runner.UnixSocketInfo
   :members:

.. autoclass:: vivarium_runner.HttpAnswer
   :members:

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
