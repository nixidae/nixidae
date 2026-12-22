# Library

What `lib.<mode>` holds for a planner of your own. [Write a
planner](../guides/planner.md) has an example.

```{nix-functions} ../../lib/core/planner.nix
:names: mkPlanner candidate venv
:prefix: pydd.
```

```{nix-functions} ../../lib/modes/evaluate.nix
:names: mkEvaluated
:prefix: pydd.evaluate.
```

## Python

A plan imports these from `pydd`.

```{eval-rst}
.. autoclass:: pydd.Planner
   :members: from_environ, add, submit

.. autoclass:: pydd.Node
   :members: output, needs

.. autoclass:: pydd.Derivation
```
