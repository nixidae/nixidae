# Evaluate Nix

An `EvalState` evaluates Nix and holds the values. It needs a store, because
evaluation can write to one. `dummy://` is a store in memory.

```{literalinclude} evaluate/evaluate.py
:language: python
```

```console
$ python evaluate.py
attrs ['broken', 'name', 'ports']
2 443
[80, 443]
hello Nix
{"name":"web","port":8080}
error:
       … while calling the 'throw' builtin
...
       error: nobody reads this
```

- **`eval_expr` and `eval_file`** give a value. A second `eval_file` of the same file
  costs almost nothing: the state keeps the first result.
- **`force` evaluates one level.** Nix is lazy, so what is inside a set or a list is
  not evaluated yet. Force a value before you read it, or you get `NixTypeError`:
  *expected a string but found a thunk*.
- **`integer`, `string_value`, `boolean`** and the others read one value. They do not
  convert: a wrong type is an error.
- **`to_json`** forces everything under a value. Use it for plain data.
- **A call takes one argument**, as in Nix. `apply_auto` takes an attribute set and
  fills in the defaults, as `nix build --arg` does.

## Errors

The errors of Nix are Python classes in `huggorm.errors`: `ThrownError`,
`MissingAttribute`, `UndefinedVarError`, `ParseError` and more. `EvalError` is the base
of the errors that an evaluation raises. A `ParseError` is not one of them. `NixError` is
the base of all, and stands for each error with no class of its own.

`str(error)` is the message with the code that caused it.
`state.render_error(error.native, show_trace=True)` adds every step, as `nix
--show-trace` does.

## Build the result

A derivation is a value too. `realise_string` builds it, and gives the path of the
output:

```{literalinclude} evaluate/build.py
:language: python
```

This store is a directory of its own, so the file is under that directory.
`real_path` finds it. With `Store("auto")`, the two paths are the same.

## Build a `.drv` that you have

`parse_derived_path` reads the notation of `nix build`: the path of the `.drv`, then `^*`
for every output or `^out,dev` for some:

```python
store = huggorm.AsyncStore("auto")
target = await store.parse_derived_path("/nix/store/...-hello.drv^*")
for result in await store.build_paths_with_results([target]):
    if error := result.error():
        print("failed:", result.path(), error)
```

`build_paths_with_results` does not raise for a failed build, and `build_paths` does. Nix
stops at the first failure, and a target that did not start has no result. Call
`huggorm.set_setting("keep-going", "true")` first to get a result for every target. A path
without `^` is not built: Nix only looks for it in a
cache. `huggorm.Store` has the same methods without `await`.

(use-the-settings-of-nix-conf)=
## Use the settings of nix.conf

Importing huggorm reads no nix.conf and no `NIX_CONFIG`. Call `load_config` first, before
you open a store or make an evaluator:

```python
huggorm.load_config()
store = huggorm.Store("auto")
```

Everything in the file then applies: the substituters, and also the features in
`experimental-features`, such as flakes. An evaluator that you made earlier keeps the
settings that it had. `huggorm.enable_experimental_feature` turns on a feature that the file
does not name.

## Evaluate a flake

```{literalinclude} evaluate/flake.py
:language: python
```

```console
$ python flake.py github:owner/repo
```

`lock_flake` reads or makes the lock file, and `call_flake` gives the outputs. An
output is evaluated when you read it.
