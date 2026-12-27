# Demos

Each recording is a real terminal session. Start one to see it, or go to the guide to do
the same.

## Search packages as you type

```{recording} recordings/search.cast
:poster: 14

The query `ripgrep` goes in letter by letter, and the list below it gets shorter. The
arrow keys move through the packages.
```

Guide: [Find a package or an option](guides/search.md#browse).

## Find an option of NixOS

```{recording} recordings/options.cast
:poster: 25

The query `nginx virtualHosts root` finds the option for the root directory of a virtual
host. The lower part shows its type, its description and its default.
```

Guide: [Find a package or an option](guides/search.md#browse).

## Follow a build as a tree

```{recording} recordings/build.cast
:poster: 20

Four builds appear as a tree. Each one gets a check mark when it ends, and then `jq`
prints the path of the output.
```

Guide: [See what a build does](guides/nix-users.md#see-what-a-build-does).

## Complete options in an editor

```{recording} recordings/language-server.cast
:poster: 6

Neovim shows the description, the type and the default of an option. Then it completes
the options of nginx that start with `reco`.
```

Guide: [The language server](language-server.md).
