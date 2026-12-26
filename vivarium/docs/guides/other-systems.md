# Run a guest that is not NixOS

Each guest kind is a module in `vivarium.kinds`. A guest imports the one
it is, and sets its options, which [](../kind-options.md) lists. Two kinds on
one guest conflict on `vivarium.kind`.

| Kind | The guest | Option |
| --- | --- | --- |
| `image` | A distribution's cloud image under the UML kernel | `vivarium.image` |
| `dinix` | [dinix](https://nixidae.org/dinix/) services with dinit as PID 1 and no NixOS, under krun or in a container | `vivarium.dinix` |
| `routeros` | MikroTik RouterOS (CHR) under QEMU | `vivarium.routeros` |
| `sonic` | SONiC under QEMU | `vivarium.sonic` |
| `vyos` | VyOS under the UML kernel | `vivarium.vyos` |
| `appliance` | Any disk image that QEMU boots; phases reach it over the network only | `vivarium.appliance` |

## Know which calls a guest answers

Most methods of a guest go to vivarium's agent, which runs in it. A call that a
guest cannot answer raises an error that says why. Only a command on an
`appliance` says no more than `not connected`.

| Kind | Commands | Files, processes, ports | Units and the journal |
| --- | --- | --- | --- |
| NixOS, `image`, `vyos` | yes | yes | yes |
| `dinix` | yes | yes | no: they ask systemd |
| `routeros`, `sonic` | on the console: RouterOS commands, or SONiC's shell | no | no |
| `appliance` | no | no | no |

- `units.wait` asks systemd. On a dinix guest, wait with
  `wait_until_succeeds("dinitctl is-started web")`.
- `reboot` asks systemd too, so a dinix guest refuses it. `power_off` works on it.
- On a console guest, wait with `wait_until_succeeds` or `until`. `memory.info`
  and `memory.drop_caches` need the agent too.
- The agent brings what it needs from the store. A cloud image needs no Python
  and no D-Bus message bus.

## Boot a cloud image

`vivarium.images` holds the cloud images known to boot:

```nix
nodes.suse = {
  imports = [ vivarium.kinds.image ];
  vivarium.image = vivarium.images.opensuse-leap-16_0 // {
    userData.users = [ { name = "ansible"; ssh_authorized_keys = [ key ]; } ];
  };
};
```

It is the distribution's userspace on our kernel: good for building and
configuring on SUSE quickly, not for certifying anything.

A run with such a guest gets a router guest, and every guest of the run
goes behind it (nixidae/nixidae#1521). The cloud image leases its uplink
address from the router, because it cannot run the relay that `vsock`
needs. A run that sets `router.enable = false` fails to evaluate.

- The runner converts the qcow2 to a sparse raw file in the run
  directory. The store keeps the qcow2: a NAR cannot hold a sparse file.
- A cloud-init NoCloud seed, built in Nix, mounts the guest's store view
  at `/nix` and the artifacts at `/artifacts` over hostfs, then starts
  the vivarium agent and the journal stream from the store. `succeed`,
  journal events and `/artifacts` work as on NixOS. Add your own
  cloud-config with `userData`.
- Interfaces come from a cloud-init network-config: vec0 by DHCP from
  the router, each of `vivarium.interfaces` matched by its MAC and renamed.
- `add_closure` makes a closure the host built visible under `/nix`,
  which runs a Nix-built tool on SUSE. `switch_to` refuses.
- With no initrd, `systemd-remount-fs` runs before udev has made
  `/dev/disk/by-uuid` and fails, so it is masked. Each image masks what
  else fails under UML, with the reason in `images.nix`.

`nix build --file . checks.suse` proves it on openSUSE Leap 16.0: boot to
`running` in about 12 seconds. In `checks.suse-ansible` a NixOS guest runs
Ansible against SUSE over a segment, with the key in the seed's `userData`.
