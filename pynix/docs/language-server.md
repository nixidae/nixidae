# The language server

`pynix-lsp` helps an editor with Nix files. It parses the file as you type, and it
evaluates your real configuration with Nix. So completion offers the options that
your configuration has, and hover shows the type and the default of each one.

```{recording} recordings/language-server.cast
:poster: 6

Neovim shows the description, the type and the default of an option. Then it completes
the options of nginx that start with `reco`.
```

## What it does

| feature | in any Nix file | with a configuration |
| --- | --- | --- |
| diagnostics | syntax errors | also an error in the evaluation |
| completion | - | options, packages and any other attribute |
| hover | - | the type, the description and the default of an option, or the value |
| go to definition | names of a `let` or a function, and paths to files | also module arguments and options |
| references, rename, highlight | names of a `let` or a function | the same |
| outline | the attributes of the file | the same |

## Install it

Add the package to the configuration of
[Getting started](getting-started.md), beside `pynix`:

```nix
environment.systemPackages = [ pynix.packages.pynix-lsp ];
```

## Set up the editor

The server speaks over standard input and output, and takes no arguments.

### Neovim

In `init.lua`, for Neovim 0.11 or later:

```{literalinclude} language-server/neovim.lua
:language: lua
```

### Helix

In `~/.config/helix/languages.toml`:

```{literalinclude} language-server/languages.toml
:language: toml
```

`hx --health nix` shows whether Helix finds the program. Helix waits 20 seconds for
an answer by default. The first evaluation can take longer, so the example sets
`timeout`.

### VS Code

Install the extension *Nix IDE* (`jnoortheen.nix-ide`), and add to
`settings.json`:

```{literalinclude} language-server/settings.json
:language: json
```

### Emacs

With `nix-mode` or `nix-ts-mode`, and Eglot, which is part of Emacs:

```{literalinclude} language-server/init.el
:language: lisp
```

## Name the configuration to evaluate

A Nix file does not say which configuration it is part of. You say it in a comment,
in one of the first five lines that are not empty:

```{literalinclude} language-server/configuration.nix
:language: nix
```

The part after `=` is a Nix expression. `moduleEntry` is a name that the server
knows: its value is the result of `lib.evalModules`. The directory of the file is
the base of a relative path.

Move the cursor to `isContainer` and ask for hover, or type `pkgs.` in the list and
ask for completion.

Use this line for a module of a flake:

```nix
# pynix-lsp: moduleEntry = (builtins.getFlake (toString ./.)).nixosConfigurations.myhost
```

For home-manager, and for other programs with modules, name the expression that
gives `config` and `options`.

### The names that the server knows

| name | the value | what you get |
| --- | --- | --- |
| `moduleEntry` | the result of `lib.evalModules` | options, `config`, and the arguments of the module such as `pkgs` |
| `terranixEntry` | `{ terranix, module, moduleSystem, tofu }` | also the resources and attributes of the OpenTofu providers |
| `easykubenixEntry` | `{ moduleSystem, openApiSchemaPath }` | also the fields of Kubernetes objects |

Any other name becomes a name in the file. This line gives completion for each path
that starts with `lib`:

```nix
# pynix-lsp: lib = (import <nixpkgs> { }).lib
```

A file can have more than one such line.

For easykubenix, `openApiSchemaPath` is a file with the OpenAPI document of your
cluster:

```{literalinclude} language-server/kubernetes.nix
:language: nix
```

And a module of it, `my-app.nix`:

```{literalinclude} language-server/my-app.nix
:language: nix
```

## Settings

`--option NAME VALUE` sets a setting of Nix, as it does for `nix`. For example,
`--option allow-import-from-derivation false` stops builds during the evaluation.
There are no other settings. `nix.conf` and `NIX_PATH` count too: `<nixpkgs>` in the
comment is the one that your editor sees.

The server evaluates with access to files and the environment, as `nix-build` does.
A comment in a file can thus run any Nix code. Open only files that you trust.

## When it is slow or silent

**The first answer is slow.** The server evaluates the configuration when you open
the file. A NixOS system takes some seconds. Files with the same line in the same
directory share one evaluation.

**An option that you just added is missing.** The server evaluates again only when
the comment changes. Restart the server to read your changes: `:lsp restart` in
Neovim, `:lsp-restart` in Helix, `M-x eglot-reconnect` in Emacs, and *Restart The Nix
Language Server Process* in VS Code.

**No completion at all.** Look for an error on the line of the comment. Without an
error, check that the comment is in the first five lines.

**No help inside braces.** The server finds options in a path such as
`services.nginx.enable`. Inside `services.nginx = { ... }` it does not, yet
(nixidae/nixidae#2026).

**The log.** The server writes to standard error, and the editor keeps it:

| editor | log |
| --- | --- |
| Neovim | `:lua vim.cmd.edit(vim.lsp.log.get_filename())` |
| Helix | `:log-open`, after a start with `hx -v` |
| Emacs | `M-x eglot-stderr-buffer` |
| VS Code | *Output*, then *Nix IDE* |
