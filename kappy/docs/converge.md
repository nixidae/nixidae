# Apply a whole cluster

`kappy.apply.apply_and_prune` stops at the first object that fails. That is
right for a small set. On a new cluster many objects fail at first, because
something that they need is still starting. `kappy.directapply.converge_direct`
continues, retries what can still work, and reports the rest:

```{literalinclude} converge/converge.py
:language: python
```

It ends when no object is left to try, or when nothing succeeds for
`settle_seconds` (one minute). An object that waits for another one has a longer
limit ([](ordering.md)). A failed object does not raise an exception, so the
program must read `report.ok`.

## What it retries

| The API server says | kappy |
| --- | --- |
| The kind is not served yet, `404`, `409`, `429`, `500`, `502`, `503` or `504` | tries again |
| Nothing: the connection fails | tries again |
| `403` because the namespace is being deleted | tries again |
| Another `403`, or an object that is not valid | reports it at once |
| A field that cannot change | reports it at once, unless you allow it to recreate the object |

## Recreate an object

A Job's template and a Service's cluster IP cannot change. To change one, delete
the object and create it again. kappy does this only when you allow it: with
`allow_recreate=True` for the whole set, or with the annotation
`kappy.dev/recreate: "true"` on one object. The annotation
`kappy.dev/no-recreate` forbids it for one object.

When the create fails after the delete, the object is gone from the cluster. kappy
reports it and does not try again. Correct the object, then run the apply again.

kappy never recreates a `PersistentVolumeClaim`, a `Secret`, a `Namespace` or a
`CustomResourceDefinition`, because the delete loses data. It recreates a
`StatefulSet` with `volumeClaimTemplates` only when the object sets
`persistentVolumeClaimRetentionPolicy.whenDeleted` to `Retain`.

## Delete what the set no longer has

`converge_direct` does not prune. It returns the objects that it wanted as its
second value. Give that to `kappy.apply.prune_generation`, and only when the
report is good.
