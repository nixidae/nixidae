/**
  The Nix versions huggorm builds, each with its `major.minor`, the
  nixpkgs component scope it starts from and every patch huggorm puts on
  it. Each patch file starts with its reason and its measurement.

  The minors are huggorm's own fact: the oldest is the base, and each
  later one is a `NIX_2_3x` name the declarations branch on. A lane
  refuses a component scope of another minor.

  The order of a list is part of the derivation. A reordered list builds
  the same Nix under a different store path.

  A lane on a fork of Nix states `upstreamVersion`, the NixOS/nix release
  the fork builds on. The minor and every declaration gate read it, not
  the fork's own version. It states its `boehmgc` too, when the fork pins
  its own collector, and the `boehmgcPatches` for that collector. A lane
  whose components link their own boost states `boost`.
*/
{ pkgs, sources }:
let
  patch = name: ./patches + "/${name}.patch";

  # A thread-local `Bindings::emptyBindings`: `ExprAttrs::eval` writes the
  # shared one from every evaluator thread. 2.36 makes it `constinit`.
  emptyBindings = patch "nix-thread-local-empty-bindings";
  # The base environment and `builtins` hold 512 slots, not 128, and a
  # write past the end throws (nixidae/nixidae#570).
  baseEnvSize = patch "nix-base-env-size";
  # `gmtime_r` for `lastModified`. Master changes the line it replaces.
  gmtime234 = patch "nix-2.34-gmtime-not-thread-safe";
  gmtimeMaster = patch "nix-master-gmtime-not-thread-safe";
  gmtime236 = patch "nix-2.36-gmtime-not-thread-safe";
  # Upstream 5c4f498d3, in 2.35 and backported to 2.34.9: an interrupted
  # thunk can be forced again (nixidae/nixidae#634). It applies after `baseEnvSize`.
  interruptedThunk234 = patch "nix-2.34-interrupted-thunk-recovers";
  # One temporary roots file per LocalStore, not per process.
  tempRoots = patch "nix-temp-roots-per-store";
  # `setOptions` sends a daemon a level other than `nix::verbosity`
  # (nixidae/nixidae#639).
  remoteVerbosity = patch "nix-remote-verbosity";
  remoteVerbosityMaster = patch "nix-master-remote-verbosity";
  remoteVerbosity236 = patch "nix-2.36-remote-verbosity";
  remoteVerbosityDeterminate = patch "nix-determinate-remote-verbosity";
  # ssh's `-v` follows `remoteVerbosity`, not the pin (nixidae/nixidae#1390).
  # It applies after the lane's `remoteVerbosity`.
  sshVerbosity = patch "nix-ssh-follows-remote-verbosity";
  # Master builds ssh's arguments as `OsStrings` outside a child.
  sshVerbosityMaster = patch "nix-master-ssh-follows-remote-verbosity";
  sshVerbosity236 = patch "nix-2.36-ssh-follows-remote-verbosity";
  sshVerbosityDeterminate = patch "nix-determinate-ssh-follows-remote-verbosity";
  # `statisticsJSON`, the `count-calls` setting, and concurrent call
  # counts.
  countCalls234 = patch "nix-2.34-count-calls";
  countCalls235 = patch "nix-2.35-count-calls";
  countCalls236 = patch "nix-2.36-count-calls";
  # A parsed path literal held its accessor, so the Store, for the life of
  # the process (nixidae/nixidae#696).
  exprPath = patch "nix-expr-path-holds-no-accessor";
  # The same, for the `ExprParseFile` every `import` allocates (nixidae/nixidae#696).
  parseFile = patch "nix-parse-file-holds-no-accessor";
  # The `open_tree` polyfill defines `AT_RECURSIVE`, which glibc 2.28
  # lacks: the manylinux build needs it. 2.34 does not call `open_tree`.
  atRecursive = patch "nix-open-tree-at-recursive";
  # A pure evaluation checks for an interrupt once per function call
  # (nixidae/nixidae#744). On 2.34 it applies after `interruptedThunk234`.
  callChecksInterrupt = patch "nix-call-function-checks-interrupt";
  # A state frees its primops; each dropped state leaked 84.5 KiB
  # (nixidae/nixidae#755).
  ownsPrimOps = patch "nix-evalstate-owns-primops";
  # 2.34 caches an lstat miss for the whole process, so a file created
  # after a miss stayed missing (nixidae/nixidae#940). 2.35 caches no stat.
  lstatMiss234 = patch "nix-2.34-lstat-miss-not-cached";
  # 2.35's `GitRepo::invalidateWorkdirInfoCache`: a git work tree read
  # once stayed as it was for the whole process.
  workdirInfo234 = patch "nix-2.34-invalidate-workdir-info-cache";
  # `fetchers::Settings::forgetSrcToStore`: an edited path copies again
  # (nixidae/nixidae#997). 2.34 keeps that map on `EvalState`.
  forgetSrcToStore = patch "nix-forget-src-to-store";
  # `unix://?local-fs=false` reads over the socket, for a daemon whose
  # store this machine cannot see (nixidae/nixidae#1138).
  udsLocalFS = patch "nix-uds-local-fs";
  # `addSignatures` leaves the path's cached path info stale, so a Store
  # that lives on answers the old signatures (nixidae/nixidae#115,
  # Lillecarl/nix#425).
  addSignatures = patch "nix-add-signatures-invalidates-path-info";
  # Master's `LocalStore::addSignatures` updates the cache itself; the
  # remote half remains.
  addSignaturesMaster = patch "nix-master-add-signatures-invalidates-path-info";
  addSignatures236 = patch "nix-2.36-add-signatures-invalidates-path-info";
  # A build in another store copies the derivations from the eval store with
  # NoCheckSigs, as the build hook does; the daemon still checks an untrusted
  # client.
  evalStoreCopy = patch "nix-eval-store-copy-no-check-sigs";
  # `setRecordDerivations`: a state records each derivation it coerces to
  # its outPath, so an SBOM reads `meta` from the value (nixidae/nixidae#1373).
  # 2.36 and master peel in one place.
  recordDerivations = patch "nix-record-derivations";
  recordDerivationsMaster = patch "nix-master-record-derivations";
  recordDerivations236 = patch "nix-2.36-record-derivations";
  # An ssh-ng client sends its settings by name to a daemon that names the
  # `set-options-by-name` feature, `pynixd-*` ones included
  # (nixidae/nixidae#1198). 2.35 builds its handshake features in a variable.
  setOptionsByName = patch "nix-set-options-by-name";
  setOptionsByName235 = patch "nix-2.35-set-options-by-name";
  # A client sends the caller's `traceparent` to a daemon that names the
  # `open-telemetry` feature, pynixd included (nixidae/nixidae#1664).
  # Determinate's client does it already. 2.36 and master also send one with
  # `AddTempRoots`, an op no earlier release has.
  openTelemetryClient234 = patch "nix-2.34-open-telemetry-client";
  openTelemetryClient235 = patch "nix-2.35-open-telemetry-client";
  openTelemetryClientMaster = patch "nix-master-open-telemetry-client";
  openTelemetryClient236 = patch "nix-2.36-open-telemetry-client";
  # Root values took the collector's global lock to allocate and to free
  # (nixidae/nixidae#1557). Last: it applies after every `eval.cc` patch.
  rootCells = patch "nix-thread-local-root-cells";
  # The store's accessors forward a dump to the one that holds the path, so
  # a mounted tree is read in one batch (nixidae/nixidae#1735). 2.34 has no
  # `CachingSourceAccessor`.
  dumpPath = patch "nix-dump-path-forwards";
  dumpPath234 = patch "nix-2.34-dump-path-forwards";
  # Master's virtual `dumpPath` takes `useCaseHack`.
  dumpPathMaster = patch "nix-master-dump-path-forwards";
  # Master makes `Registry::read` the free `readRegistry`; 2.36 keeps it.
  registryReadMaster = patch "nix-master-registry-read";
  # A filtered source is sent to the store only when the store lacks it:
  # sg1's render sent 453 MiB of valid paths per evaluation
  # (nixidae/nixidae#1763).
  filteredSource = patch "nix-filtered-source-checks-the-store";
  # An IFD whose outputs the eval store holds does not go to the build
  # store: 203 round-trip builds cost sg1's render 16 s (nixidae/nixidae#1755).
  ifdEvalStore = patch "nix-ifd-reads-the-eval-store";
  # A dynamic derivation's `.drv` resolves from either store and gets a
  # root first: a collection of dynhetz's eval store deleted one while an
  # `ekn` apply resolved it (nixidae/nixidae#1837). 2.34 has no
  # `outputs-query.cc`.
  producedDerivation = patch "nix-produced-derivation-either-store";
  producedDerivationMaster = patch "nix-master-produced-derivation-either-store";
  # ssh starts from a vfork()ed child that only makes system calls: a fork()
  # copied the page tables of a large process for each ssh-ng connection
  # (nixidae/nixidae#1755). Each lane's libutil differs; each applies last.
  # Upstream 116ae93b ("libstore: Use spawnProgram in SSHMaster") does the
  # same with its own vfork() child: a lane whose Nix holds it drops this.
  sshWithoutFork234 = patch "nix-2.34-ssh-starts-without-fork";
  sshWithoutFork235 = patch "nix-2.35-ssh-starts-without-fork";
  # An in-memory NAR grows a std::string, not a 64 KiB realloc per chunk:
  # upstream 9e8e50cd5412, which master and 2.36 hold. The quadratic copy
  # cost the TSAN lanes their timeout (nixidae/nixidae#1795, #1797).
  dumpBufferAmortized234 = patch "nix-2.34-dump-buffer-amortized";

  determinate = import ./determinate.nix { inherit pkgs sources; };
in
{
  nix_2_34 = {
    minor = "2.34";
    components = pkgs.nixVersions.nixComponents_2_34 or null;
    patches = [
      emptyBindings
      baseEnvSize
      gmtime234
    ]
    ++ pkgs.lib.optional (pkgs.lib.versionOlder pkgs.nixVersions.nixComponents_2_34.version "2.34.9") interruptedThunk234
    ++ [
      tempRoots
      remoteVerbosity
      sshVerbosity
      countCalls234
      exprPath
      parseFile
      callChecksInterrupt
      ownsPrimOps
      lstatMiss234
      workdirInfo234
      udsLocalFS
      addSignatures
      recordDerivations
      setOptionsByName
      openTelemetryClient234
      rootCells
      dumpPath234
      filteredSource
      ifdEvalStore
      sshWithoutFork234
      dumpBufferAmortized234
    ];
  };
  nix_2_35 = {
    minor = "2.35";
    components = pkgs.nixVersions.nixComponents_2_35 or null;
    patches = [
      emptyBindings
      baseEnvSize
      gmtime234
      tempRoots
      remoteVerbosity
      sshVerbosity
      countCalls235
      atRecursive
      exprPath
      parseFile
      callChecksInterrupt
      ownsPrimOps
      forgetSrcToStore
      udsLocalFS
      addSignatures
      recordDerivations
      setOptionsByName235
      openTelemetryClient235
      rootCells
      dumpPath
      filteredSource
      ifdEvalStore
      producedDerivation
      sshWithoutFork235
      dumpBufferAmortized234
    ];
  };
  # Master's patches as they stood when 2.36.0 left it, as files of their
  # own: master's move on. 2.36 starts ssh without a fork already, and its
  # virtual `dumpPath` is 2.35's, with no `useCaseHack`.
  nix_2_36 = {
    minor = "2.36";
    components = pkgs.nixVersions.nixComponents_2_36 or null;
    patches = [
      baseEnvSize
      gmtime236
      tempRoots
      remoteVerbosity236
      sshVerbosity236
      countCalls236
      atRecursive
      exprPath
      parseFile
      callChecksInterrupt
      ownsPrimOps
      forgetSrcToStore
      udsLocalFS
      addSignatures236
      recordDerivations236
      setOptionsByName235
      openTelemetryClient236
      rootCells
      dumpPath
      filteredSource
      ifdEvalStore
      producedDerivationMaster
    ];
    # 2.36 uses `#embed`, as master does.
    wheels = false;
  };
  # Nix master's own packaging on the `nix-master` pin
  # (`nix/shared/nix-master.nix`). The daily pin bump moves that pin, so a
  # patch that stops applying fails here first. A release nixpkgs holds
  # an older master, so a pin in `byNixpkgs` has no git lane.
  #
  # No minor of its own: the lane is whatever minor master's `.version`
  # states, and its patches are against master. It holds every gate true,
  # `masterGates` too, so a master at a later minor needs no edit here.
  git = {
    minor = pkgs.lib.versions.majorMinor pkgs.nixVersions.nixComponents_git.version;
    master = true;
    components = pkgs.nixVersions.nixComponents_git;
    inherit (pkgs.nixVersions.nixComponents_git) boost;
    patches = [
      baseEnvSize
      gmtimeMaster
      tempRoots
      remoteVerbosityMaster
      sshVerbosityMaster
      countCalls236
      atRecursive
      exprPath
      parseFile
      callChecksInterrupt
      ownsPrimOps
      forgetSrcToStore
      udsLocalFS
      addSignaturesMaster
      recordDerivationsMaster
      setOptionsByName235
      openTelemetryClientMaster
      rootCells
      dumpPathMaster
      filteredSource
      ifdEvalStore
      producedDerivationMaster
      registryReadMaster
    ];
    # Nix master uses `#embed`, which needs GCC 15. Every PyPA image
    # ships gcc-toolset-14 (nixidae/nixidae#660).
    wheels = false;
  };
  # Determinate Nix (nixidae/nixidae#1054). Not `tempRoots`: each
  # LocalStore creates its own file with O_EXCL and deletes none
  # (`createTempRootsFile`). Not `parseFile`: `ExprParseFile` is a stack
  # object that holds a reference, so it pins no accessor. Not `exprPath`
  # and not the p1 races of nixidae/nixidae#1794: the fork has both
  # (`Exprs::pathAccessors`, `loadP1Speculative`).
  determinate = {
    minor = "2.36";
    fork = "determinate";
    inherit (determinate)
      components
      upstreamVersion
      boehmgc
      boost
      ;
    patches = [
      # No initial-exec TLS, or Python cannot dlopen libnixexpr.
      (patch "nix-determinate-dynamic-tls")
      # libnixutil aborts the process on any `std::logic_error` thrown.
      (patch "nix-determinate-no-cxa-throw-interposer")
      # A `path:` store path opened from the host, not the store.
      (patch "nix-determinate-path-input-in-store")
      # A caught error kept its Store alive for the life of the process.
      (patch "nix-determinate-failed-value-releases-its-error")
      # An interrupted thunk evaluates again, as upstream's does.
      (patch "nix-determinate-interrupted-thunk-recovers")
      # A Python primop on a fiber needs the fiber's stack bounds.
      (patch "nix-determinate-fiber-stack")
      # `std::hash<git_oid>` loaded a size_t from a byte array.
      (patch "nix-determinate-git-oid-hash-aligned")
      # Root value slots came from one list under one mutex
      # (nixidae/nixidae#1557).
      (patch "nix-determinate-thread-local-root-slots")
      # The store's accessors forward a dump to the one that holds the
      # path (nixidae/nixidae#1735).
      (patch "nix-determinate-dump-path-forwards")
      # `gmtime_r` in `describe`; `emitTreeAttrs` has it upstream.
      (patch "nix-determinate-gmtime-not-thread-safe")
      baseEnvSize
      remoteVerbosityDeterminate
      sshVerbosityDeterminate
      countCalls236
      atRecursive
      callChecksInterrupt
      ownsPrimOps
      (patch "nix-determinate-forget-src-to-store")
      udsLocalFS
      addSignatures236
      evalStoreCopy
      recordDerivations236
      setOptionsByName235
      filteredSource
      ifdEvalStore
      producedDerivationMaster
    ];
    # The fork's collector is newer bdwgc: the same seven changes as
    # `boehmgcPatches` below, where its code moved.
    boehmgcPatches = [
      (patch "bdwgc-determinate-tolerate-suspend-thread-exit-race")
      (patch "bdwgc-determinate-log-file-pid")
      (patch "bdwgc-determinate-late-interior-pointers")
      (patch "bdwgc-determinate-clear-collection-residue")
      (patch "bdwgc-determinate-clear-signal-frame-slack")
      (patch "bdwgc-determinate-heap-avoids-half-words")
      (patch "bdwgc-determinate-hide-stack-end")
    ];
    # libexpr links wasmtime, which `nix/manylinux` does not build.
    wheels = false;
  };

  # Gates only the master lane holds: a declaration branches on a minor no
  # release lane has yet. Each is a `NIX_2_3x` name in declare.py and
  # mypy.ini. Master at any later minor holds them all true.
  masterGates = [
    "2.36"
    "2.37"
  ];

  # On the collector a lane links when it states none of its own, after
  # nixpkgs' own `nixDependencies` configuration: the large config and a
  # 1 MiB initial mark stack.
  boehmgcPatches = [
    # `pthread_kill` gives EINVAL, not ESRCH, for a thread that exits
    # during a stop-the-world.
    (patch "boehmgc-tolerate-suspend-thread-exit-race")
    # The first `%d` in `GC_LOG_FILE` is the process id.
    (patch "boehmgc-log-file-pid")
    # `GC_set_all_interior_pointers` after `GC_init` keeps offset 0
    # (nixidae/nixidae#638).
    (patch "bdwgc-late-interior-pointers")
    # A collection leaves mark stack entries on the collecting thread's
    # stack and in its vector registers, and the next collection keeps
    # what they point at (nixidae/nixidae#1624).
    (patch "boehmgc-clear-collection-residue")
    # A suspended thread's stack is scanned through the kernel's signal
    # frame, whose unwritten parts hold stale pointers (nixidae/nixidae#1624).
    (patch "boehmgc-clear-signal-frame-slack")
    # Two 32-bit numbers in one word can name an address just above a
    # 4 GiB line, and keep what the heap has there (nixidae/nixidae#2512).
    (patch "bdwgc-heap-avoids-half-words")
    # The record of a thread holds the end of its stack, which is the
    # first address of heap mapped right above it (nixidae/nixidae#2512).
    (patch "bdwgc-hide-stack-end")
  ];
}
