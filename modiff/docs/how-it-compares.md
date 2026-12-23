# How modiff compares

## Only what was evaluated

Nix is lazy: it computes a value when something reads it. modiff evaluates the
`--force` paths and records which values that needed. An edit adds a module
through `extendModules`. modiff then evaluates the same values again and compares
them.

It never computes a value of the original configuration that the first evaluation
did not need. Such a value prints as `«thunk»`. An option that no build reads is
therefore not in the cascade, and when an edit sets such an option, modiff says
so.

A value whose evaluation threw an error prints as `«failed»`.

## One value at two paths

A configuration often holds one value at many paths. Its changes show at the
first path. Each other path shows one row, `= same as <first path>`.

## Which derivations it lists

modiff lists the difference between what the `--force` paths need to build before
the edit and after it. A package that only an assertion reads is not in the list.

When no `--force` path is a derivation, its `drvPath` or its output path, there is
nothing to build. The row then reads *Derivations evaluated*. It lists the
derivations that the two evaluations made, and one of them can be a derivation
that no build uses.
