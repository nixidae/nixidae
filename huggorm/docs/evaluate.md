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

## Evaluate a flake

```{literalinclude} evaluate/flake.py
:language: python
```

```console
$ python flake.py github:owner/repo
```

`lock_flake` reads or makes the lock file, and `call_flake` gives the outputs. An
output is evaluated when you read it.
