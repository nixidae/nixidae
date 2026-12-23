# A CLOS fabric of FRR switches

Two spines, two leaves and three servers, each a small User-Mode Linux
guest. The switches run FRR: BGP unnumbered between them, EVPN for VLANs that
span the leaves, and a VRF that routes between those VLANs. The numbers follow
NVIDIA's Cumulus Linux reference design.

```console
$ nix build --file . checks.frr-clos                                # in the sandbox
$ nix run --file . checks.frr-clos.driver -- --out ./out --break l2 # pause before `l2`
```

| Phase | What it shows |
| --- | --- |
| `underlay` | Every loopback reaches every other, over two spines. |
| `l2` | VLAN 10 is one network across both leaves, on VNI 10. |
| `l3` | VLAN 10 reaches VLAN 20, routed in the VRF `RED` on L3 VNI 4001. |
| `failover` | The runner cuts one uplink of a leaf, then both. |

The topology is data. `clos.nix` makes the guests and the phases' settings
from it, so another leaf or server is one more entry.

```{literalinclude} ../../examples/frr-clos/default.nix
:language: nix
:start-at: "topology = {"
```
