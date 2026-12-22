# Get completion and manual pages

The package holds completions for bash, zsh and fish, and a manual page for each
command.

## NixOS and home-manager

The completions work when pynix is in `environment.systemPackages` or
`home.packages`, and your shell is on:

```nix
{
  programs.fish.enable = true; # or programs.zsh.enable, programs.bash.enable
}
```

Start a new shell, and press Tab:

```console
$ pynix build --file '<nixpkgs>' --attr hel<TAB>
```

A Tab after `--attr` evaluates the file, and offers the attributes that are there.

## Without either

`nix profile` links the files into `~/.nix-profile/share`. A shell reads them there
if `XDG_DATA_DIRS` names that directory, which the installer of Nix sets up. For
zsh, add the directory before `compinit`:

```zsh
fpath+=(~/.nix-profile/share/zsh/site-functions)
```

## Manual pages

```console
$ man pynix
$ man pynix-build
```

They hold the same text as `--help` and the [reference](../pynix/reference.md).

## When Tab offers nothing

A completion has five seconds. [Configuration](../pynix/configuration.md) says how
to give it more, and how to see why one failed.
