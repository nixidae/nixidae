# kappy

The apply engine of [easykubenix](https://nixidae.org/easykubenix/), as a Python
library. kappy applies a set of Kubernetes objects with server-side apply, then
deletes the objects that an earlier apply made and this one does not have. It
uses [kr8s](https://github.com/kr8s-org/kr8s), and it does not need Nix.

The name plays on [kapp](https://carvel.dev/kapp/), whose job it does.

```{toctree}
:maxdepth: 1
:caption: Start

getting-started
```

```{toctree}
:maxdepth: 1
:caption: Guides

converge
ordering
testing
```

```{toctree}
:maxdepth: 1
:caption: Reference

api
```

```{toctree}
:maxdepth: 1
:caption: Explanation

how-an-apply-works
```
