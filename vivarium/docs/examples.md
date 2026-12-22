# Examples

Each example is a directory in `examples/`. A check runs each one in the Nix
sandbox. The ones with a page of their own also have a README with the
commands you type, and the check runs those commands from the host.

| Example | What it shows |
| --- | --- |
| [web-devenv](examples/web-devenv.md) | A web server that your browser reaches by name, over HTTPS |
| [k8s-devenv](examples/k8s-devenv.md) | A Kubernetes cluster to develop an app on |
| [routeros-lab](examples/routeros-lab.md) | Nine MikroTik routers for learning networks |
| [ipsec](examples/ipsec.md) | Site-to-site IPsec with strongSwan: seven guests, twelve phases |
| [frr-clos](examples/frr-clos.md) | A data centre fabric of FRR switches: BGP, EVPN, a failover |
| [pytest-host](guides/pytest.md) | Tests that a plain `pytest` runs against guests |

```{toctree}
:hidden:

examples/web-devenv
examples/k8s-devenv
examples/routeros-lab
examples/ipsec
examples/frr-clos
```
