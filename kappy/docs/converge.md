# Apply a whole cluster

`kappy.apply.apply_and_prune` stops at the first object that fails. That is
right for a small set. On a new cluster many objects fail at first, because
something that they need is still starting. `kappy.directapply.converge_direct`
continues, retries what can still work, and reports the rest:

```{literalinclude} converge/converge.py
:language: python
```

It ends when every object is applied, or when nothing succeeds for
`settle_seconds` (one minute). A failed object does not raise an exception, so
the program must read `report.ok`.

## What it retries

| The API server says | kappy |
| --- | --- |
| The kind is not served yet, `404`, `409`, `429` or a `5xx` error | tries again |
| `403` because the namespace is being deleted | tries again |
| Another `403`, or an object that is not valid | reports it at once |
| A field that cannot change | reports it, or recreates the object |

## Recreate an object

A Job's template and a Service's cluster IP cannot change. To change one, delete
the object and create it again. kappy does this only when you allow it: with
`allow_recreate=True` for the whole set, or with the annotation
`kappy.dev/recreate: "true"` on one object. The annotation
`kappy.dev/no-recreate` forbids it for one object.

kappy never recreates a `PersistentVolumeClaim`, a `Secret`, a `Namespace` or a
`CustomResourceDefinition`, because the delete loses data.

## Delete what the set no longer has

`converge_direct` does not prune. It returns the objects that it wanted as its
second value. Give that to `kappy.apply.prune_generation`, and only when the
report is good.
