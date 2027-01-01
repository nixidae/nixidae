/**
  Runs the example of each getting-started page, against this tree.

  A page shows its example from `<source>/docs/getting-started/`. The files
  fetch the projects with `fetchTarball`, as a reader does. Here that call
  returns the source in this tree, and `<nixpkgs>` is the caller's `pkgs`.

  An example that needs a cluster, a host or a guest is evaluated and not
  run. The check holds its derivation path and builds nothing of it.
*/
{
  lib,
  pkgs,
  sources,
}:
let
  fetchTarball =
    url:
    let
      name = builtins.match "https://github.com/nixidae/([a-z-]+)/archive/(main|HEAD).tar.gz" url;
    in
    if url == "https://github.com/pyproject-nix/pyproject.nix/archive/HEAD.tar.gz" then
      sources.pyproject-nix
    else if name == null then
      throw "nix/doc-examples.nix: an example fetches ${url}, which is no source of this repository"
    else
      sources.${lib.head name};

  # A source that reads its own lock takes the siblings of another commit.
  importSource =
    path:
    let
      value = import path;
    in
    if path == "nixpkgs" then
      { }: pkgs
    # nixvenv has no lock: a reader who leaves out `sources` gets an error.
    else if lib.elem path (lib.attrValues sources) && lib.pathExists "${path}/nix/sources.nix" then
      args: value (lib.optionalAttrs ((lib.functionArgs value) ? sources) { inherit sources; } // args)
    else
      value;

  load = builtins.scopedImport {
    inherit fetchTarball;
    # What `<name>` calls. A CI runner has no NIX_PATH.
    __findFile = _: name: name;
    import = importSource;
    builtins = builtins // {
      inherit fetchTarball;
      import = importSource;
    };
  };

  example =
    source: file:
    let
      value = load (sources.${source} + "/docs/getting-started/${file}");
    in
    if lib.isFunction value then value { inherit pkgs; } else value;

  # The first Nix block of a README, which GitHub shows and no page includes.
  readme =
    source:
    let
      text = lib.readFile (sources.${source} + "/README.md");
      block = lib.head (lib.splitString "```" (lib.elemAt (lib.splitString "```nix\n" text) 1));
    in
    load (builtins.toFile "README.nix" block);

  # A NixOS module, in the smallest system that evaluates.
  system = source: file: (systemOf source [ file ]).build.toplevel;

  systemOf =
    source: files:
    (import (pkgs.path + "/nixos/lib/eval-config.nix") {
      system = null;
      modules = map (file: load (sources.${source} + "/docs/${file}")) files ++ [
        {
          nixpkgs.pkgs = pkgs;
          boot.isContainer = true;
          # An example may name its own, as a reader's configuration does.
          system.stateVersion = lib.mkDefault lib.trivial.release;
        }
      ];
    }).config.system;

  # Each guide of pynixd, with the pages it builds on.
  pynixdGuides =
    let
      guide =
        files:
        systemOf "pynixd" (
          [ "getting-started/configuration.nix" ] ++ map (file: "guides/${file}.nix") files
        );
    in
    lib.mapAttrs (_: guide) {
      remote-builders = [ "remote-builders" ];
      reverse-controller = [ "reverse-controller" ];
      reverse-builder = [ "reverse-builder" ];
      cloud-builders = [ "cloud-builders" ];
      build-routes = [
        "cloud-builders"
        "build-routes"
      ];
      binary-cache = [ "binary-cache" ];
      ssh-clients = [ "ssh-clients" ];
      no-daemon = [ "no-daemon" ];
      garbage-collection = [
        "no-daemon"
        "garbage-collection"
      ];
      cold-tier = [
        "no-daemon"
        "cold-tier"
      ];
      bucket-store = [ "bucket-store" ];
      bucket-gc = [
        "bucket-store"
        "bucket-gc"
      ];
      monitoring = [ "monitoring" ];
      upgrades = [ "upgrades" ];
    };

  # A plan runs only in a builder with recursive-nix, which this check is not.
  pyddGuides = lib.genAttrs [ "python" "cargo" "npm" "planner" ] (
    guide: load (sources.pydd + "/docs/guides/${guide}")
  );
  # Each mode that the getting-started page offers.
  pyddModes = lib.mapAttrs' (
    mode: pydd:
    lib.nameValuePair "pydd-mode-${mode}" (
      pydd.python.uv { project = sources.pydd + "/docs/getting-started"; }
    )
  ) (load sources.pydd { inherit sources; }).lib;

  deployment = example "easykubenix" "deployment.nix";

  nixvenvProject = load (sources.nixvenv + "/docs/project") { inherit pkgs; };
  ghanixRender = load (sources.ghanix + "/docs/render/workflows.nix") { inherit pkgs; };
  easykubenixReadme = deployment.extend { modules = [ (readme "easykubenix") ]; };
  easykubenixGuide =
    files:
    deployment.extend {
      modules = map (file: load (sources.easykubenix + "/docs/guides/${file}.nix")) (
        [ "apply" ] ++ files
      );
    };
  nixkubeGuide =
    files:
    (example "nixkube" "deployment.nix").extend {
      modules = map (file: load (sources.nixkube + "/docs/guides/${file}.nix")) files;
    };
  easykubenixTofu = easykubenixGuide [
    "gitops"
    "opentofu"
  ];
  easykubenixRoot = (load sources.easykubenix { inherit pkgs sources; }).lib.easykubenix {
    class = "root";
    modules = [ (load (sources.easykubenix + "/docs/guides/root.nix")) ];
  };

  files = source: "${sources.${source}}/docs/getting-started";

  pynixTasks = load (sources.pynix + "/docs/guides/tasks/tasks.nix") { inherit pkgs; };

  dinixHello = example "dinix" "hello.nix";
  dinixImage = load (sources.dinix + "/docs/containers/image.nix") { inherit pkgs; };

  evaluated = {
    dinix-image = dinixImage;
    havsorm = system "havsorm" "nixos/configuration.nix";
    kappy = example "kappy" "env.nix";
    modiff = (example "modiff" "configuration.nix").config.unit;
    nixkube = (example "nixkube" "deployment.nix").manifestJSONFile;
    pydd = example "pydd" "env.nix";
    pydd-python = pyddGuides.python.app;
    pydd-shell = pyddGuides.python.shell;
    pydd-cargo = pyddGuides.cargo;
    pydd-cargo-tests = pyddGuides.cargo.tests;
    pydd-npm = pyddGuides.npm;
    pydd-planner = pyddGuides.planner.planner;
    pynix = system "pynix" "getting-started/configuration.nix";
    pynix-lsp = system "pynix" "language-server/configuration.nix";
    pynix-tasks-fmt = pynixTasks.fmt;
    pynix-tasks-lint = pynixTasks.lint.nix;
    pynix-lsp-kubernetes = pkgs.writeText "objects.json" (
      builtins.toJSON
        (load (sources.pynix + "/docs/language-server/kubernetes.nix") { inherit pkgs; })
        .moduleSystem.config.kubernetes.objects.default.ConfigMap.hello.data
    );
    pynixd = system "pynixd" "getting-started/configuration.nix";
    vivarium = example "vivarium" "test.nix";
    vivarium-nixos-test = load (sources.vivarium + "/docs/guides/nixos-tests/simple-vm.nix") { };
    vivarium-cluster = (load (sources.vivarium + "/docs/guides/clusters/cluster.nix") { }).demo;
    easykubenix-root = easykubenixRoot.config.units.node1.nixos.config.system.build.toplevel;
    easykubenix-sops = pkgs.writeText "units.json" (
      builtins.toJSON
        (easykubenixGuide [
          "gitops"
          "sops"
        ]).config.kubernetes.deploymentUnits.shop.rawFiles
    );
  }
  // lib.mapAttrs' (
    name: system: lib.nameValuePair "pynixd-${name}" system.build.toplevel
  ) pynixdGuides
  // pyddModes;

  pynixdSettings = lib.mapAttrs (
    _: system: system.build.etc + "/etc/pynixd/pynixd.json"
  ) pynixdGuides;
  pynixdPython = (load sources.pynixd { inherit pkgs sources; }).packages.pynixd.venv;
in
pkgs.runCommand "nixidae-doc-examples"
  {
    evaluated = builtins.toJSON (
      lib.mapAttrs (_: drv: builtins.unsafeDiscardStringContext drv.drvPath) evaluated
    );
    pynixdSettings = builtins.toJSON pynixdSettings;
    passAsFile = [
      "evaluated"
      "pynixdSettings"
    ];
  }
  ''
    export HOME=$TMPDIR
    mkdir $out
    cp "$evaluatedPath" $out/evaluated.json

    echo "ghanix: the workflow is YAML with the steps of the page"
    cp ${example "ghanix" "ci.nix"} $out/ghanix.yml
    grep "nix build --file ." $out/ghanix.yml
    (mkdir ghanix && cd ghanix && ${lib.getExe ghanixRender.update} && ls .github/workflows/build.yml)
    echo ${
      lib.escapeShellArg (builtins.toJSON (readme "ghanix" { inherit pkgs; }))
    } > $out/ghanix-readme.json

    echo "dinix: dinit starts both services"
    ${lib.getExe' dinixHello.config.userWrapper "dinit"} --user --socket-path $TMPDIR/dinit > $out/dinix &
    dinit=$!
    until ${lib.getExe pkgs.curl} --fail --silent localhost:8080 | grep "Hello World"; do
      kill -0 $dinit
      sleep 0.2
    done
    grep ready $out/dinix
    kill $dinit; wait $dinit

    echo "nixvenv: the venv imports httpx"
    ${example "nixvenv" "venv.nix"}/bin/python -c 'import sys, httpx; print(sys.prefix)' | tee $out/nixvenv

    echo "nixvenv: the packaged project runs"
    ${nixvenvProject.app}/bin/hello | grep "hello from httpx"
    ${nixvenvProject.test}/bin/python -c 'import hello, pytest'

    echo "huggorm: hello.py adds a path to a store"
    ${example "huggorm" "env.nix"}/bin/python ${files "huggorm"}/hello.py | tee $out/huggorm
    grep -E '^/nix/store/[a-z0-9]{32}-hello$' $out/huggorm

    # Not build.py: a chroot store needs a sandbox, and this build has no user namespace for one.
    echo "huggorm: the evaluation guide runs"
    (
      cd ${sources.huggorm}/docs/evaluate
      python=${example "huggorm" "env.nix"}/bin/python
      $python evaluate.py | tee $out/huggorm-evaluate
      $python session.py
      $python worker.py
      mkdir $TMPDIR/flake
      echo '{ outputs = _: { answer = 42; }; }' > $TMPDIR/flake/flake.nix
      $python flake.py path:$TMPDIR/flake
    )
    grep "nobody reads this" $out/huggorm-evaluate

    echo "havsorm: salt-call applies the state"
    cp -r --no-preserve=mode ${files "havsorm"} havsorm
    (cd havsorm && ${example "havsorm" "env.nix"}/bin/salt-call --local --config-dir conf state.apply hello) | tee $out/havsorm
    grep "hello from Linux" $out/havsorm

    echo "pytest-agent: the example has two failures with one cause"
    cp -r --no-preserve=mode ${files "pytest-agent"} pytest-agent
    (
      cd pytest-agent
      export PATH=${example "pytest-agent" "env.nix"}/bin:$PATH
      ! pytest --agent
      pytest-agent digest | tee $out/pytest-agent
      sed -i 's/"pear": 3/"pear": 3, "plum": 4/' test_cart.py
      pytest-agent rerun
    )
    grep "2x  KeyError: 'plum'" $out/pytest-agent

    echo "pynixd: the settings of each guide load"
    ${pynixdPython}/lib/venv/bin/python ${./doc-examples-pynixd.py} "$pynixdSettingsPath" | tee $out/pynixd
    ${pynixdPython}/lib/venv/bin/pynixd check-settings ${sources.pynixd}/docs/settings/pynixd.json

    echo "easykubenix: the manifest fits the schemas"
    ls -d ${deployment.config.validation.schemaCheck}
    cp ${deployment.manifestYAMLFile} $out/easykubenix.yaml
    grep "mode: production" $out/easykubenix.yaml
    ls -d ${easykubenixReadme.config.validation.schemaCheck}

    echo "nixkube: the guides fit the schemas"
    ls -d ${
      (nixkubeGuide [
        "csi"
        "nri"
        "nri-systems"
      ]).config.validation.schemaCheck
    }
    ls -d ${(nixkubeGuide [ "bundle" ]).config.validation.schemaCheck}
    ls -d ${(nixkubeGuide [ "nixos-rollout" ]).config.validation.schemaCheck}

    echo "easykubenix: the guides fit the schemas"
    ls -d ${(easykubenixGuide [ "gitops" ]).config.validation.schemaCheck}
    ls -d ${(easykubenixGuide [ "secrets" ]).config.validation.schemaCheck}
    ls -d ${easykubenixTofu.config.deployment.units.names.instance.config.tofu.schemaCheck}
    grep FallbackToLogsOnError ${(easykubenixGuide [ "helm" ]).manifestYAMLFile}
    grep "units: cluster names node1" ${easykubenixRoot.config.units.cluster.kubernetes.internal.manifestYAMLFile}
  ''
