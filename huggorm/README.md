# huggorm

Nix, from Python. huggorm binds libstore, libexpr and libflake through
[nanobind](https://nanobind.readthedocs.io). Each call has a sync form and an
async form. The async form also runs in a worker process or on another host.

```python
import huggorm

store = huggorm.Store("dummy://?read-only=false")
state = huggorm.EvalState(store)
print(state.eval_expr("{ ports = [ 80 443 ]; }").to_json())
```

```console
{"ports":[80,443]}
```

- [Documentation](https://nixidae.org/huggorm/)
- [Getting started](https://nixidae.org/huggorm/getting-started.html): add
  huggorm to a Python environment.
- [Architecture](https://nixidae.org/huggorm/architecture.html): how a
  declaration becomes a binding, and how to add a method.
- [Issues](https://github.com/nixidae/nixidae/issues?q=label%3A%22source%3A%20huggorm%22)

Bindings to Nix, in any language, are discussed in the Matrix room
[#nix-bindings:nixos.org](https://matrix.to/#/#nix-bindings:nixos.org).
