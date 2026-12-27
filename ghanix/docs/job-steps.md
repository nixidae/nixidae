# Give a job its first steps

Most jobs start with the same steps: check out, make room on the disk, install
Nix, connect a cache. A job asks for them by name:

```nix
jobs.test = {
  runs-on = "ubuntu-latest";
  ghanix = {
    checkout.enable = true;
    nix.install = {
      enable = true;
      settings.trusted-users = [ "root" "runner" ];
    };
    nix.cachix = {
      enable = true;
      name = "my-cache";
    };
    userNamespaces.enable = true;   # the Nix sandbox, and passt
    openKvm.enable = true;          # x64 runners only
    limits.enable = true;           # nofile, memlock and nproc for guests
  };
  steps = [ { run = "nix build --file . thing"; } ];
};
```

These steps come before the steps that the job writes for itself, in a fixed
order: checkout, disk space, Nix, remote builder, cachix, user namespaces, KVM,
limits.
`freeDiskSpace` is on by default. Set `freeDiskSpace.enable = false` in
a job that needs no room.

[Workflow options](options.md) describes each option, under `jobs.<name>.ghanix`.

## Run a job on pynixd

[pynixd](https://nixidae.org/pynixd/) can be the Nix daemon of the job:

```nix
ghanix.nix = {
  install = {
    enable = true;
    daemon = "pynixd";
    pynixdGhaCache = true;
  };
  cachix = {
    enable = true;
    name = "my-cache";
    publicKeys.my-cache = "my-cache.cachix.org-1:...";
  };
};
```

The options mean the same as with Nix's own daemon, but ghanix does the work itself:

- pynixd comes from a tarball, with the Nix that it was built with. There is no
  `install-nix-action`, and `nix.install.version` is an error.
- nix.conf names each cachix cache and its key. There is no `cachix-action`.
- A step at the end pushes the paths that pynixd built. A path that came from a cache is
  not one of them. A run without the secret `CACHIX_AUTH_TOKEN` pushes nothing, and
  `skipPush = true` leaves the step out.
- `pynixdGhaCache` uses the GitHub Actions cache of the repository too. pynixd asks it only
  for a path that no other cache has. The last step of the job waits for the uploads.

## Put a step in another place

The same steps are functions in `lib.steps`. Call one where the job needs it:

```nix
jobs.test.steps = [
  (ghalib.steps.checkout { fetchDepth = 0; })
  { run = "./prepare.sh"; }
  (ghalib.steps.installNix { })
];
```

[Steps](steps.md) lists the functions and their arguments. It also has the
steps that no job option gives, such as artifacts and GitHub Pages.

ghanix pins each action to a commit hash. An action moves when you update ghanix.

## Time limits

Each function of `lib.steps` gives its step a `timeout-minutes`, well above the
measured time. The limit stops a step that hangs. Each function takes another
value as `timeoutMinutes`. `lib.withTimeout` puts a limit on a step of your own:

```nix
(ghalib.withTimeout 20 { run = "nix build --file . thing"; })
```

`ghanix.deriveTimeout.enable = true` on a job sets the limit of the whole job to the sum of
its steps, plus `ghanix.deriveTimeout.slack`. Every step then needs a `timeout-minutes`. The evaluation stops when one has none:

```text
ghanix: a step of this job declares no timeout-minutes, so `ghanix.deriveTimeout` cannot
sum the job's cap. Give the step one, or set the job's timeout-minutes itself.
```

The step is one of your own, because the functions of `lib.steps` set theirs. Wrap it in
`lib.withTimeout`. A `timeout-minutes` on the job wins over the sum.

## What the schema checks

A workflow accepts only the keys that the schema declares. Another key is an
evaluation error. A job and a step accept every key, so a new key of GitHub's
works at once. A typing error in one therefore passes:

```nix
jobs.a.steps = [ { run = "true"; tiemout-minutes = 5; } ];
# renders "tiemout-minutes": 5, and GitHub ignores it
```

ghanix removes the `ghanix` attribute from each job when it renders. GitHub
refuses a workflow that has a job key it does not know.
