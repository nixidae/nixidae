# Make an object wait for another

kappy orders objects by kind, and two annotations order them further. Each is a
JSON string.

## By kind

`resource_priority` maps a kind to a number. A lower number comes first. A kind
with no number gets 1000. Without this argument, every kind has the
same number.

```python
await apply_and_prune(
    objects,
    resource_priority={"Namespace": 10, "CustomResourceDefinition": 20, "Deployment": 100},
    ...
)
```

`apply_and_prune` applies all objects of one number before the next. After a
group with CustomResourceDefinitions it waits until the API server serves them.

## Wait until an object exists

`kappy.dev/after` holds back the creation of an object. Use it when a controller
reads another object once, at the start, and does not look again. This Cluster
waits for its password:

```yaml
metadata:
  annotations:
    kappy.dev/after: |
      [{"apiVersion": "v1", "kind": "Secret", "namespace": "db", "name": "app-password"}]
```

Only `converge_direct` reads this annotation. It waits up to `wait_seconds` (15
minutes). An object that exists already is updated without waiting.

## Wait until an object works

An accepted admission policy is not in effect at once. A Pod that is created
too early misses the policy. `kappy.dev/probe` holds every later object until a
dry-run request shows that the policy acts:

```yaml
metadata:
  annotations:
    kappy.dev/probe: |
      {
        "object": {"apiVersion": "v1", "kind": "ConfigMap",
                   "metadata": {"name": "probe", "namespace": "default"}},
        "denied": "require-owner-label"
      }
```

`denied` is a part of the message that the refusal must contain. Use `matches`
in its place for a policy that changes objects: it holds the fields that the
answer must have.

- Put the probe on the last object of a policy, which is its binding. The policy
  does nothing without the binding.
- The object in the probe must be valid in every other way, in a namespace that
  exists, with a name that nothing has.

`converge_direct` waits up to `ready_seconds` (10 minutes). `apply_and_prune`
reads a probe only when you pass `ready_seconds`.
