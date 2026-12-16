# The sources in this tree. nix/wire.nix, lock-subtrees and josh-export all
# read this list.
#
#   repo     the repository josh exports the source to
#   package  a package of its flake, and the attribute path of the same
#            package in nixidae's default.nix; `josh-export --verify`
#            requires the two to be one derivation. null for a source with
#            no flake.
#   filter   optional: the josh filter of the export, `:/<name>` unless
#            given. A renamed folder keeps its history with
#            `:rev(<=PARENT_SHA:/<old>,_:/<new>)`, PARENT_SHA being the
#            commit before the move.
{
  dinix = {
    repo = "nixidae/dinix";
    package = null;
  };
  # The organisation's profile and community files. The monorepo's own
  # `.github/` holds its workflows, so the directory is `dotgithub`.
  dotgithub = {
    repo = "nixidae/.github";
    package = null;
  };
  easykubenix = {
    repo = "nixidae/easykubenix";
    package = {
      flake = "default";
      root = "easykubenix.packages.default";
    };
  };
  ghanix = {
    repo = "nixidae/ghanix";
    package = null;
  };
  havsorm = {
    repo = "nixidae/havsorm";
    package = {
      flake = "default";
      root = "havsorm.packages.default";
    };
  };
  huggorm = {
    repo = "nixidae/huggorm";
    package = {
      flake = "default";
      root = "huggorm.packages.default";
    };
  };
  kappy = {
    repo = "nixidae/kappy";
    package = {
      flake = "default";
      root = "kappy.packages.default";
    };
  };
  modiff = {
    repo = "nixidae/modiff";
    package = {
      flake = "default";
      root = "modiff.packages.default";
    };
  };
  nixkube = {
    repo = "nixidae/nixkube";
    package = {
      flake = "default";
      root = "nixkube.docs.default";
    };
  };
  nixvenv = {
    repo = "nixidae/nixvenv";
    package = null;
  };
  pydd = {
    repo = "nixidae/pydd";
    package = {
      flake = "default";
      root = "pydd.packages.default";
    };
  };
  # The folder was `nanopynix/`. The filter keeps its history.
  pynix = {
    repo = "nixidae/pynix";
    package = {
      flake = "default";
      root = "pynix.packages.default";
    };
    filter = ":rev(<=783b087944c56c6d330c7e6cf9e930edefd55315:/nanopynix,_:/pynix)";
  };
  pynix-review = {
    repo = "nixidae/pynix-review";
    package = {
      flake = "default";
      root = "pynix-review.packages.default";
    };
  };
  pynixd = {
    repo = "nixidae/pynixd";
    package = {
      flake = "default";
      root = "pynixd.packages.default";
    };
  };
  # Moved out of nanopynix/pytest-agent. The filter keeps its history.
  pytest-agent = {
    repo = "nixidae/pytest-agent";
    package = {
      flake = "default";
      root = "pytest-agent.packages.default";
    };
    filter = ":rev(<=169bc76e5ba295acca6346dfa3eb66829ee13a74:/nanopynix/pytest-agent,_:/pytest-agent)";
  };
  vivarium = {
    repo = "nixidae/vivarium";
    package = {
      flake = "umlKernel";
      root = "vivarium.packages.umlKernel";
    };
  };
}
