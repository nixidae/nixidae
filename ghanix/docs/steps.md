# Steps

`lib.steps` holds functions that return one step of a job. Each argument with
a default can be left out: `steps.checkout { }`.

```{nix-functions} ../steps.nix
:prefix: steps.
:names: checkout installNix installPynixd pushBuilt cachix remoteBuilder freeDiskSpace userNamespaces openKvm limits verifyClosure uploadArtifact downloadArtifact preparePages uploadPages deployPages ghaCacheCredentials ghaCacheWait pynixdLog
```
