# Prepare directories and users

A Nix image has no `/etc/passwd`, and a Nix build cannot set an owner. dinix makes
both when the container starts.

## Directories

A Nix build cannot `chown`, so a directory that needs an owner or a mode has to
be made at startup. `dirs` does that:

```nix
dirs."/run/sshd" = { mode = "0755"; uid = 0; gid = 0; };
mustExist."/data" = { kind = "dir"; };
```

`mustExist` creates nothing. It checks, and stops the container when the check
fails. That is for what a volume is supposed to provide: an unmounted volume
otherwise surfaces as whichever service touches the path first, failing in its
own vocabulary. Checks run before `dirs` is made.

Both are done by `dinix-init`, a small Rust binary in this repository:

- **330 KiB, with no crate dependencies.** It links the C library that dinit
  links too, so it adds one store path to an image.
- **It cannot run a program.** There is no `exec` step and there must never be
  one; that is the whole reason it exists instead of a shell. Unknown steps are
  rejected rather than ignored.
- It refuses to touch a symlink. `create_dir_all` succeeds on a symlink to a
  directory, and both `set_permissions` and `chown` follow symlinks, so
  anything able to plant one could otherwise choose what got chowned.
- Owners are numeric. This runs before the services do, so the user database
  may not be in place yet and a name would be a lookup that cannot be relied on.

Setting either option adds a `dinix-init` service that `boot` depends on, and
every other service gets `after: dinix-init`. Without the `after`, `boot` would
start `dinix-init` and the critical services together.

## Users

`users.files` is a store path holding `etc/passwd`, `etc/group`, `etc/shadow`
and `etc/nsswitch.conf`, as real files rather than symlinks. Mount those into a
container one file at a time: a volume over `/etc` hides the `/etc/hosts` and
`/etc/resolv.conf` the runtime puts there and takes out name resolution.

**Under Kubernetes, a file at a time means `subPath`, and a `subPath` mount
never updates.** The kubelet refreshes whole-directory mounts only: "A
container using a ConfigMap as a `subPath` volume mount will not receive
ConfigMap updates." So mounting the user database a file at a
time and rotating it without restarting the pod cannot both be true. Restart
the pod, or mount a directory somewhere harmless and symlink into it.

**No shadow entry can match a password, and there is no option to set a hash.**
Nix normalises store permissions to world-readable, so a hash here would be a
hash published to every user and process on the host. Mount a real shadow file
over this one if an account has to log in with a password.

The field is `*`, not the `!` that `passwd -l` writes. Both refuse every
password. But OpenSSH on Linux compiles in `!` as its locked-account marker,
and with PAM off it then refuses the account outright — key login included,
with `User root not allowed because account is locked`. Measured against
OpenSSH 10.5p1, `platform.c`.

A process calling `getpwuid` on its own uid fails outright when that uid is
missing from passwd, so the content matters even where nothing reads the file.

`users.installAtRuntime` writes the database into the root filesystem at
startup instead. It is off by default, and turning it on makes
`containerWrapper` a shell script with rsync and coreutils in its closure.
