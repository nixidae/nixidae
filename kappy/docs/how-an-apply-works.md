# How an apply works

## Labels say who owns what

kappy keeps no list of what it applied. It puts the environment label on every
object, and the cluster is the record. The *scope* of an apply is every object
with that label and its value.

A unit is a part of an environment that you apply alone. Your objects carry the
unit label, and `unit="web"` narrows the scope to them. kappy refuses the apply
when one of the objects does not carry that unit.

## The steps

1. Sort the objects into groups by kind ([](ordering.md)).
2. For each group: resolve each kind through the API server's discovery, put
   the environment label on each object, and apply it.
3. Wait until the CustomResourceDefinitions of the group are established. With
   `ready_seconds`, also wait until each probed object is in effect.
4. List the objects in the scope, and delete each one that this apply did not
   produce.

Each apply takes a field that another manager holds. A server-side apply without
this fails with a conflict, and the configuration would then not say what the
cluster has.

## What a prune deletes

The prune lists the kinds of this apply, and the kinds that `prune_kinds` names with
their `apiVersion`, such as `prune_kinds={"ConfigMap": "v1"}`. When several API groups
serve a kind of that name, it lists all of them. It keeps an object while the apply holds
one of the same kind, namespace and name in any group.
Without `prune_kinds`, the last object of a kind stays when you remove it,
because no other object names the kind.

It lists every kind before it deletes anything. A list that fails therefore
deletes nothing.

An object in the scope stays when one of these is true:

- It has the annotation `kappy.dev/no-prune`, with any value. Use it on an object
  whose deletion destroys data elsewhere, such as a bucket claim. kappy reads the
  annotation from the object in the cluster, so apply it before you remove the object
  from your set.
- It has an owner. The owner would create it again, or its data would be lost.
- No manager that delivers configuration ever applied it. Somebody copied the
  label by hand, or a controller did.
- `protect` names it.

`prune=False` stops after the apply.

`prune_generation(..., dry_run=True)` returns what a prune deletes, and deletes
nothing. A deleted CustomResourceDefinition or Namespace also takes the objects
in it, and those are not in the answer.

## Apply again quickly

`cache` takes an object that remembers what was applied
(`kappy.apply.ApplyCache`). kappy then skips an object that did not change. The
skipped object is still part of the set, so the prune keeps it.
