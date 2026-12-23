# Run an SSH server in a container

`services/openssh.nix` renders `sshd_config`, runs `sshd`, and supplies the
three things sshd needs from the system around it. One entry in
`system.services` is one sshd. `dinixSource` is the archive that you import dinix
from:

```nix
system.services.sshd = {
  imports = [ (lib.modules.importApply "${dinixSource}/services/openssh.nix" { inherit (pkgs) openssh; }) ];
  openssh.hostKeys = [ "/keys/ssh_host_ed25519_key" ];
  openssh.settings.PermitRootLogin = "prohibit-password";
  dinit.service.dinix.critical = true;
};
```

`settings` is one attribute per `sshd_config` keyword. A keyword that may
repeat, `HostKey` and `Port` among them, takes a list and becomes one line for
each element.

**Host keys are mounted, not built.** A key is a secret, and everything in the
Nix store is readable by every process on the host. Each path in `hostKeys`
also becomes a `mustExist` check, so a volume that is not mounted stops the
container with the path in the message.

**The mode has to be 0400 or 0600.** sshd checks the mode of a private key
only when the file belongs to the user running sshd — which in a container is
root, and so is the file. A Kubernetes secret arrives 0644 unless
`defaultMode` says otherwise, and a store path is 0444. Both fail: sshd prints
`UNPROTECTED PRIVATE KEY FILE`, ignores the key, and then exits because it has
none. Measured against OpenSSH 10.5p1, `authfile.c`.

`openssh.generateHostKeys.enable` makes them at startup instead, with a
`keygen` sub-service that `sshd` depends on. `ssh-keygen -A` makes a key of
every type that has none, so it is one exec with no shell and it is safe to
run again. Two things to know: `-f` takes a **prefix**, not a directory, so
keys land in `<root>/etc/ssh/`; and on a volume that keeps nothing the host
identity changes at every restart, which a client that remembers the old one
refuses to connect to.

dinix also writes the `sshd` account into the user database and makes
`/var/empty` mode 0755 owned by root. Both are conditions sshd checks itself
and exits over: the privilege separation user name is compiled in, and the
privilege separation directory must not be writable by group or others. A
Kubernetes `emptyDir` and a `podman --tmpfs` both arrive 1777, so the mode is
set rather than assumed.

`dinit.service.dinix.critical` defaults to `false`, which starts sshd and lets
it crash and restart without taking the container down. Set it to `true` where
sshd is the reason the container exists.

**An ssh container needs a shell, and dinix does not put one there.** sshd runs
the login shell named in `passwd`, and then looks for the command on a PATH of
`/usr/bin:/bin:/usr/sbin:/sbin` that it compiles in. A Nix closure has none of
those, so a login succeeds and then every command fails. Put busybox or
coreutils at `/bin` in the image, or point the account's `shell` at a store
path. Nothing dinix runs itself needs this.

## sshd without root

`openssh.rootless = true` on the service is the shape for a container that must not run as
root. sshd decides this by its own uid rather than by configuration, so the
option tells dinix which shape to render. Measured against OpenSSH 10.5p1 by
running both:

- **A rootless sshd serves one account: its own.** It cannot change uid, so it
  accepts the login and then exits with `Failed to set uids`. The client sees
  the connection reset.
- It needs no privilege separation, so dinix writes no `sshd` account and does
  not make `/var/empty`. sshd asks for neither when its uid is not 0.
- **It cannot bind below port 1024.** The default port becomes 2222, and dinix
  refuses a privileged port rather than letting sshd fail at startup.
- A host key it does not own escapes the mode check above, because sshd only
  checks a key belonging to the user running it. A root-owned store path
  therefore loads. That is not a reason to put a key in the store, which
  publishes it to every process on the host.

Add that one account to `users.users` with the uid the container runs as. sshd
calls `getpwnam` on the login name and reports `invalid user` when it finds
nothing, which names neither the uid nor the file. dinix writes root and nobody
and no one else.
