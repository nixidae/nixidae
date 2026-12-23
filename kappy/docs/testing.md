# Test code that applies objects

`kappy.testing.FakeApi` stands in for the cluster. It records what was applied
and deleted, and it needs no network. This test proves that a dropped object is
deleted:

```{literalinclude} testing/test_deploy.py
:language: python
```

```console
$ pytest test_deploy.py
```

- `resources` names the kinds that the cluster serves. A request for another
  kind fails the test, so a test cannot pass by asking for nothing.
- `listed` names objects that exist before the test.
- `extra_metadata` gives one of them metadata. A prune deletes only an object
  that your field manager applied, so `old` names it here.
- `deny` makes the list of a kind fail with a status code, such as
  `{"Secret": 403}`.
- `patched`, `deleted` and `managers` record what the code did.

`FakeApi` stores metadata and checks no schema. Test the objects themselves with
a server-side dry run.
