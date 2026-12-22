# React to events in Nix

A reactor SLS can be `#!nix` too. The function also gets the event's
`tag` and `data`:

```nix
#!nix
{ tag, data, ... }:
{
  "sync-${data.id}"."local.saltutil.sync_grains" = [ { tgt = data.id; } ];
}
```

The reactor renders one event at a time, in one process, so its
evaluator stays warm: the files it evaluated stay evaluated from one
event to the next. A file that holds `import <nixpkgs> { }` gave
`hello.drvPath` in 205 ms fresh and 9 ms warm. A derivation needs an
[`eval_store`](configuration.md) other than the default. Before each render, the
evaluator checks every file it holds: a fileserver file by the content
the fileserver serves now, a file on disk by its mtime and size. On any
change it evaluates everything again. This part is broken now for files
of the fileserver: restart the master after an edit
([the defect](https://github.com/nixidae/nixidae/issues/2013)). A reaction still blocks the next
event, so start an orchestration for anything long.
