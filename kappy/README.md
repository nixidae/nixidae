# kappy

The apply engine of [easykubenix](https://github.com/nixidae/easykubenix), as a Python library.
It applies a set of Kubernetes objects with server-side apply, then deletes the objects that an earlier apply made and
this one does not have. It uses [kr8s](https://github.com/kr8s-org/kr8s), and it does not need Nix.
The name plays on [kapp](https://carvel.dev/kapp/), whose job it does.

```python
await apply_and_prune(
    objects,
    api=await kr8s.asyncio.api(),
    environment="dev",
    environment_label="example.com/environment",
    unit_label="example.com/unit",
    field_manager="example",
)
```

The documentation is at [nixidae.org/kappy](https://nixidae.org/kappy/): how to install it, how to apply a whole
cluster, how to test code that uses it, and what a prune deletes.

Work happens in [nixidae](https://github.com/nixidae/nixidae), which exports this repository.
Issues go to its tracker, labelled `source: kappy`.
