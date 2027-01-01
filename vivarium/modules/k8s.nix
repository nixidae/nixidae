# A kubeadm node: a container runtime, kubelet, and the images to feed them.
#
# Everything a node can know about itself lives here.  Everything that
# needs to know about the *other* nodes -- the join command, which pod
# subnet each one was given, the routes between them -- is left to the
# test, which is the only thing that has the whole cluster in view.  That
# keeps this module free of peer lists and lets the same three lines
# describe a one-node cluster or a five-node one.
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.services.vivarium-k8s;
  images = pkgs.callPackage ./k8s-images.nix {
    inherit (cfg) imageTags;
    kubernetes = cfg.package;
    pause = cfg.pausePackage;
  };

  kubernetes = cfg.package;
  # The unit that serves the CRI, and where. `vivarium-k8s-cri.target` names the
  # unit, so `bring_up` waits for either without knowing which.
  cri =
    {
      containerd = {
        unit = "containerd.service";
        socket = "unix:///run/containerd/containerd.sock";
      };
      crio = {
        unit = "crio.service";
        socket = "unix:///run/crio/crio.sock";
      };
    }
    .${cfg.cri};
  criSocket = cri.socket;

  # The node's address on the segment.  vec0 is the relay's NAT, and every
  # guest sits behind it on the same 10.0.2.x address -- so a node that
  # let kubelet pick its own IP would register the same InternalIP as
  # every other node, and the API server would talk to whichever one it
  # happened to reach.
  #
  # Every address on vec1, the primary (`vivarium.lan.address`) first: a
  # dual-stack node registers one InternalIP per family, and kubelet's
  # --node-ip takes them comma-separated. The control plane advertises the
  # primary.
  bare = cidr: lib.head (lib.splitString "/" cidr);
  address = config.vivarium.lan.address;
  primary = lib.optional (address != null) address;
  nodeIps = map bare (
    primary ++ lib.filter (a: !(lib.elem a primary)) (config.vivarium.interfaces.vec1.addresses or [ ])
  );
  nodeIp = if nodeIps == [ ] then "0.0.0.0" else lib.concatStringsSep "," nodeIps;
  advertiseAddress = if nodeIps == [ ] then "0.0.0.0" else lib.head nodeIps;
  # A template's instance has its address from the runner at launch, so
  # `vivarium-k8s-join --node-ip` sets it, and kubeadm writes it to
  # kubeadm-flags.env. A `--node-ip` here as well would come last and win.
  inherit (config.vivarium) template;
  # Behind the router, the node's address there, as a label the router's
  # LoadBalancer controller reads (`UPLINK_LABEL` in vivarium_lb/model.py).
  # An instance's comes from `vivarium-k8s-join --node-labels` too.
  uplinkLabel = "vivarium.dev/uplink-address";
  kubeletArgs =
    lib.optionalAttrs (!template) { node-ip = nodeIp; }
    // lib.optionalAttrs (!template && config.vivarium.uplink.proxy == "router") {
      node-labels = "${uplinkLabel}=${config.vivarium.router.address config.vivarium.index}";
    };
  # host:port, with an IPv6 host in brackets.
  hostPort =
    host: port:
    if lib.hasInfix ":" host then "[${host}]:${toString port}" else "${host}:${toString port}";

  # kubeadm takes extraArgs as a list of name/value pairs from v1beta4 on.
  args = lib.mapAttrsToList (name: value: { inherit name value; });

  # The `--feature-gates` value both kubeadm's control-plane components and
  # kubelet read.  Empty when the option is, so nothing is written for a test
  # that names no gate.
  featureGatesArg = lib.concatStringsSep "," (
    lib.mapAttrsToList (name: value: "${name}=${lib.boolToString value}") cfg.featureGates
  );

  /*
    YAML 1.2, and not `pkgs.formats.yaml`, which is 1.1.

    The 1.1 writer puts `%YAML 1.1` and a document start over every mapping,
    and kubeadm's reader refuses the directive outright: a file holding one
    document and nothing else fails as "did not find expected <document
    start>", measured on 1.36.  Concatenating four of them is worse still --
    the separator in front of the second opens an empty document, which fails
    as "kind and apiVersion is mandatory".

    1.2 writes the mapping and nothing above it, which is what a reader that
    splits a stream on `---` wants.  Kubernetes reads 1.2 happily; the one
    thing to keep in mind is that 1.1's octal-looking scalars are gone, so a
    file mode belongs in a configuration here as the decimal number the API
    takes (420, not 0644).  Nix has no octal literal, so nothing here can
    write one by accident.
  */
  yaml = pkgs.formats.yaml_1_2 { };

  /*
    The store, mounted where it is actually needed.

    Every image here is a handful of symlinks into /nix/store
    (`includeStorePaths = false` in ./k8s-images.nix), so each container
    built from one needs the store to resolve them.  There are two ways to
    arrange that, and only one of them is honest.

    The tempting one is containerd's `base_runtime_spec`, which adds a
    mount to *every* container on the node in three lines.  It also makes
    the node lie: a pod that never asked for the store gets it anyway, so
    anything whose job is to put /nix into a pod -- nixkube, for one --
    can no longer be told apart from the node doing it.  A test of such a
    thing passes with its subject switched off.

    So the mount goes where it belongs.  kubeadm patches the four static
    pods and CoreDNS; `bring_up` patches kube-proxy, which kubeadm applies
    from a manifest baked into itself and offers no patch target for.  A
    test that schedules a pod of its own declares the volume itself, the
    way any pod on any cluster would.
  */
  storeVolume = {
    name = "nix-store";
    hostPath = {
      path = "/nix/store";
      type = "Directory";
    };
  };

  storeMount = {
    name = "nix-store";
    mountPath = "/nix/store";
    readOnly = true;
  };

  # A strategic-merge patch, which merges `containers` by name -- so naming
  # the one container is enough and nothing else in the pod is touched.
  podPatch =
    container:
    yaml.generate "patch-${container}.yaml" {
      spec = {
        containers = [
          {
            name = container;
            volumeMounts = [ storeMount ];
          }
        ];
        volumes = [ storeVolume ];
      };
    };

  deploymentPatch =
    container:
    yaml.generate "patch-deployment-${container}.yaml" {
      spec.template.spec = {
        containers = [
          {
            name = container;
            volumeMounts = [ storeMount ];
          }
        ];
        volumes = [ storeVolume ];
      };
    };

  /*
    What kubeadm will apply, named the way it looks them up.

    `<target>+<patchtype>.<extension>`, and the targets are fixed:
    etcd, kube-apiserver, kube-controller-manager, kube-scheduler,
    kubeletconfiguration and corednsdeployment.  kube-proxy is not among
    them -- see `bring_up`.
  */
  storePatches = lib.optionalAttrs (cfg.images == "nix") {
    "etcd+strategic.yaml" = podPatch "etcd";
    "kube-apiserver+strategic.yaml" = podPatch "kube-apiserver";
    "kube-controller-manager+strategic.yaml" = podPatch "kube-controller-manager";
    "kube-scheduler+strategic.yaml" = podPatch "kube-scheduler";
    "corednsdeployment+strategic.yaml" = deploymentPatch "coredns";
  };
  patchFiles = storePatches // cfg.kubeadmPatches;
  kubeadmPatches = pkgs.linkFarm "kubeadm-patches" (
    lib.mapAttrsToList (name: path: { inherit name path; }) patchFiles
  );
  # kubeadm reads patches only where a configuration names a directory.
  withPatches = lib.optionalAttrs (patchFiles != { }) {
    patches.directory = "${kubeadmPatches}";
  };

  nodeRegistration = {
    inherit criSocket;
  }
  // lib.optionalAttrs (cfg.images == "nix") {
    # There is no registry to reach: everything came from
    # k8s-load-images.service before kubelet was allowed to start.
    imagePullPolicy = "Never";
  }
  // {
    # A guest has no swap, one CPU and not much memory, and /proc/config.gz
    # is not compiled in -- all of which kubeadm would rather refuse than
    # warn about.
    ignorePreflightErrors = [
      "Swap"
      "SystemVerification"
      "NumCPU"
      "Mem"
    ];
    kubeletExtraArgs = args kubeletArgs;
  };

  /*
    Deadlines, scaled for a guest that is a process on a shared builder.

    kubeadm's defaults assume a machine where the API server answers in
    milliseconds.  Under UML the control plane takes minutes to become
    healthy, and every one of these firing looks like a different bug --
    a join that "cannot reach the API server", a kubelet that "is not
    healthy", an etcd that "timed out".
  */
  timeouts = {
    controlPlaneComponentHealthCheck = "15m";
    kubeletHealthCheck = "10m";
    kubernetesAPICall = "5m";
    etcdAPICall = "5m";
    tlsBootstrap = "15m";
    discovery = "10m";
  };

  initConfig = yaml.generate "kubeadm-init.yaml" (
    {
      apiVersion = "kubeadm.k8s.io/v1beta4";
      kind = "InitConfiguration";
      localAPIEndpoint = {
        inherit advertiseAddress;
        bindPort = 6443;
      };
      inherit nodeRegistration timeouts;
    }
    // withPatches
    // lib.optionalAttrs (cfg.skipAddons != [ ]) {
      skipPhases = map (addon: "addon/${addon}") cfg.skipAddons;
    }
  );

  controlPlaneComponents = [
    "apiServer"
    "controllerManager"
    "scheduler"
  ];

  clusterConfig = yaml.generate "kubeadm-cluster.yaml" (
    {
      apiVersion = "kubeadm.k8s.io/v1beta4";
      kind = "ClusterConfiguration";
      # Pinned, or kubeadm asks dl.k8s.io what "stable" means and a
      # sandboxed guest waits out the DNS timeout before failing.
      kubernetesVersion = "v${kubernetes.version}";
      networking = {
        inherit (cfg) podSubnet serviceSubnet;
      };
      etcd.local = {
        dataDir = "/var/lib/etcd";
        # etcd measures the cluster in disk latency, and a UML block device
        # is slow enough that the defaults cost it an election every few
        # minutes.
        extraArgs = args {
          heartbeat-interval = "500";
          election-timeout = "5000";
        };
      };
    }
    // lib.optionalAttrs (cfg.controlPlaneEndpoint != null) { inherit (cfg) controlPlaneEndpoint; }
    # Only when set: a kept cluster's fingerprint is this file, and an added
    # default key would refuse every kept environment once.
    // lib.optionalAttrs (cfg.cluster != "kubernetes") { clusterName = cfg.cluster; }
    // lib.filterAttrs (_: component: component != { }) (
      lib.genAttrs controlPlaneComponents (
        name:
        let
          given =
            lib.optionalAttrs (cfg.featureGates != { }) { feature-gates = featureGatesArg; }
            // cfg.extraArgs.${name};
        in
        lib.optionalAttrs (given != { }) { extraArgs = args given; }
      )
    )
  );

  kubeletConfig = yaml.generate "kubeadm-kubelet.yaml" (
    {
      apiVersion = "kubelet.config.k8s.io/v1beta1";
      kind = "KubeletConfiguration";
      cgroupDriver = "systemd";
      failSwapOn = false;
      /*
        Not /etc/resolv.conf.  With networkd that is a symlink to
        resolved's stub, which names 127.0.0.53 -- an address that inside a
        pod's own network namespace is the pod, so CoreDNS forwards to
        itself and its loop detector shoots it.

        Under `images = "nix"` this is a file that resolves nothing at all;
        see it below.  Under `"pull"` it is resolved's *other* file, the
        one listing the real upstream servers DHCP gave the guest, because
        a pod on such a node has names to resolve: the node pulls from
        registry.k8s.io, and whatever it deploys may substitute from a
        binary cache.  Measured -- with the unroutable file, nixkube's init
        container spends its life on "Resolving timed out after 15000
        milliseconds" against nixkube.cachix.org.
      */
      resolvConf =
        if cfg.images == "nix" then "/etc/vivarium-k8s/resolv.conf" else "/run/systemd/resolve/resolv.conf";
      # Nothing here is fast, and a CRI call that takes a minute on a
      # loaded builder is normal rather than a hung runtime.
      runtimeRequestTimeout = "15m";
      # The defaults evict everything the moment a 1 GB guest gets busy,
      # which reads as pods mysteriously disappearing mid-test.
      evictionHard = {
        "memory.available" = "50Mi";
        "nodefs.available" = "5%";
        "imagefs.available" = "5%";
      };
    }
    /*
      With no CoreDNS, do not point pods at a resolver that is not there.

      kubeadm creates the `kube-dns` Service as part of the CoreDNS addon,
      so skipping the addon means the address kubelet hands to every pod --
      10.96.0.10 by default -- has no Service behind it at all.  Not an
      empty one that would answer with a refusal: nothing, so kube-proxy
      writes no rule and the packets are dropped.  A single lookup then
      costs the resolver's whole timeout chain, several times over for the
      search domains, and a container that resolves one name on startup
      looks hung for minutes.

      An empty `clusterDNS` makes kubelet give pods the node's own
      resolvConf instead, which resolves nothing either but says so at
      once.
    */
    // lib.optionalAttrs (lib.elem "coredns" cfg.skipAddons) { clusterDNS = [ ]; }
    // lib.optionalAttrs (cfg.featureGates != { }) { inherit (cfg) featureGates; }
    // cfg.kubeletSettings
  );

  proxyConfig = yaml.generate "kubeadm-proxy.yaml" {
    apiVersion = "kubeproxy.config.k8s.io/v1alpha1";
    kind = "KubeProxyConfiguration";
    mode = "iptables";
    # Zero means "leave nf_conntrack_max alone".  kube-proxy's default
    # sizes the table from the core count and the node's memory, and on a
    # guest this small it picks a number the kernel refuses.
    conntrack = {
      maxPerCore = 0;
      min = 0;
    };
  };

  # kubeadm reads one file and splits it on ---, so the documents have to
  # arrive concatenated rather than as four --config arguments.  The
  # separator goes in front, not behind: a trailing one leaves an empty
  # final document.  Each part is a bare mapping; see the yaml note above.
  kubeadmConfig = pkgs.runCommand "kubeadm-config.yaml" { } ''
    for part in ${initConfig} ${clusterConfig} ${kubeletConfig} ${proxyConfig}; do
      echo ---
      cat "$part"
    done > $out
  '';

  # The node's CNI, written once its podCIDR is known: see k8s-cni.py.
  cniSetup = pkgs.writers.writePython3Bin "vivarium-k8s-cni" {
    flakeIgnore = [ "E501" ];
  } ./k8s-cni.py;

  # The runtime's image import and list, and where it keeps its images.
  # CRI-O reads containers-storage, which is podman's.
  criImages =
    let
      ctr = lib.getExe' pkgs.containerd "ctr";
      podman = lib.getExe pkgs.podman;
    in
    {
      containerd = {
        import = [
          ctr
          "--namespace"
          "k8s.io"
          "images"
          "import"
          "--local"
          "--discard-unpacked-layers"
          "-"
        ];
        list = [
          ctr
          "--namespace"
          "k8s.io"
          "images"
          "list"
          "-q"
        ];
        store = "/var/lib/containerd";
      };
      crio = {
        import = [
          podman
          "load"
        ];
        list = [
          podman
          "images"
          "--format"
          "{{.Repository}}:{{.Tag}}"
        ];
        store = "/var/lib/containers";
      };
    }
    .${cfg.cri};

  # Seconds. Measured at a load of 50 to 70 and on GitHub's runners: 190 to
  # more than 230 (nixidae/nixidae#2236).
  importWithin = 600;

  # Images into the runtime, at boot and for `vivarium load`: see k8s-import.py.
  importImages = pkgs.writers.writePython3Bin "vivarium-k8s-import" { flakeIgnore = [ "E501" ]; } (
    pkgs.replaceVars ./k8s-import.py {
      import = builtins.toJSON criImages.import;
      list = builtins.toJSON criImages.list;
    }
  );

  # A JoinConfiguration with no discovery: `vivarium-k8s-join` adds it,
  # and a control plane's certificate key.
  joinBase =
    controlPlane:
    {
      apiVersion = "kubeadm.k8s.io/v1beta4";
      kind = "JoinConfiguration";
      inherit nodeRegistration timeouts;
    }
    // lib.optionalAttrs controlPlane {
      controlPlane.localAPIEndpoint = {
        inherit advertiseAddress;
        bindPort = 6443;
      };
    }
    // withPatches;

  joinConfig =
    {
      controlPlane,
      endpoint,
      token,
      hash,
    }:
    yaml.generate "kubeadm-join.yaml" (
      lib.recursiveUpdate (joinBase controlPlane) (
        {
          discovery.bootstrapToken = {
            apiServerEndpoint = endpoint;
            inherit token;
            caCertHashes = [ hash ];
          };
        }
        // lib.optionalAttrs controlPlane {
          controlPlane.certificateKey = lib.concatStrings (lib.genList (_: "00") 32);
        }
      )
    );

  joinNode = pkgs.writers.writePython3Bin "vivarium-k8s-join" { flakeIgnore = [ "E501" ]; } (
    pkgs.replaceVars ./k8s-join.py {
      template = pkgs.writeText "kubeadm-join.json" (
        builtins.toJSON (joinBase (cfg.role == "control-plane"))
      );
      kubeadm = lib.getExe' kubernetes "kubeadm";
    }
  );

  storageRoot = "/var/lib/vivarium-storage";

  /*
    A default StorageClass, and the volumes behind it.  See
    `services.vivarium-k8s.persistentVolumes`.

    One document, as a `v1 List`, because `yaml.generate` writes a single
    mapping and `kubectl apply` reads a List as the resources in it.

    The capacity is a label and not a limit: nothing enforces a hostPath
    volume's size.  It is `vivarium.diskSize` because that *is* the bound --
    the volumes are directories on the guest's root image, which also holds
    everything else the guest writes.  A fixed number here would be a claim
    the disk cannot honour, and the only thing that goes wrong is silence:
    a claim binds, the writes fail later with ENOSPC, and the PV still says
    it had room.

    The number is the whole disk, so it is still generous rather than
    honest -- it simply cannot be exceeded.

    `WaitForFirstConsumer` with `nodeAffinity`, the way a `local` volume is
    written.  The directory is on one node, so the scheduler has to place the
    pod before the claim can bind, or a multi-node cluster binds a claim to a
    directory on a machine the pod is not on.

    `Retain`, because there is no deleter to call: nothing reclaims a
    released volume here, and a test that wants a clean one starts a new
    guest.
  */
  storageManifest = yaml.generate "vivarium-storage.yaml" {
    apiVersion = "v1";
    kind = "List";
    items = [
      {
        apiVersion = "storage.k8s.io/v1";
        kind = "StorageClass";
        metadata = {
          name = "standard";
          annotations."storageclass.kubernetes.io/is-default-class" = "true";
        };
        provisioner = "kubernetes.io/no-provisioner";
        volumeBindingMode = "WaitForFirstConsumer";
        reclaimPolicy = "Retain";
      }
    ]
    ++ map (index: {
      apiVersion = "v1";
      kind = "PersistentVolume";
      metadata.name = "${config.networking.hostName}-${toString index}";
      spec = {
        capacity.storage = "${toString config.vivarium.diskSize}Mi";
        accessModes = [ "ReadWriteOnce" ];
        persistentVolumeReclaimPolicy = "Retain";
        storageClassName = "standard";
        hostPath = {
          path = "${storageRoot}/${toString index}";
          type = "DirectoryOrCreate";
        };
        nodeAffinity.required.nodeSelectorTerms = [
          {
            matchExpressions = [
              {
                key = "kubernetes.io/hostname";
                operator = "In";
                values = [ config.networking.hostName ];
              }
            ];
          }
        ];
      };
    }) (lib.range 1 cfg.persistentVolumes);
  };

  /*
    The OCI runtimes a pod can ask for by `runtimeClassName`, beside runc.

    crun and youki are more runcs: same shim, same spec, another binary.
    runsc is gVisor, and brings its own shim. Its `systemd-cgroup` matches the
    `SystemdCgroup` runc gets -- kubelet hands every runtime a cgroup parent
    in the systemd form, and runsc refuses one it was not told to expect.
    kata runs each pod in a QEMU VM of its own, through its own shim.
  */
  runtimeHandlers = {
    crun = {
      runtime_type = "io.containerd.runc.v2";
      options = {
        BinaryName = lib.getExe pkgs.crun;
        SystemdCgroup = true;
      };
    };
    youki = {
      runtime_type = "io.containerd.runc.v2";
      options = {
        BinaryName = lib.getExe pkgs.youki;
        SystemdCgroup = true;
      };
    };
    runsc = {
      runtime_type = "io.containerd.runsc.v1";
      options = {
        TypeUrl = "io.containerd.runsc.v1.options";
        ConfigPath = toString (
          (pkgs.formats.toml { }).generate "runsc.toml" {
            runsc_config.systemd-cgroup = "true";
          }
        );
      };
    };
    kata = {
      runtime_type = "io.containerd.kata.v2";
      options.ConfigPath = kataConfig;
    };
    kata-rs = {
      runtime_type = "io.containerd.kata.v2";
      # Both of Kata's shims have the same file name.
      runtime_path = lib.getExe kataRs;
      options.ConfigPath = "${kataRs}/share/defaults/kata-containers/runtime-rs/configuration-qemu-runtime-rs.toml";
    };
  };

  # Not nixpkgs' 3.32.0, whose guest kernel oopses in virtio-fs; see the
  # package. A kata-runtime >= 4.0.0 in nixpkgs replaces it.
  kata = pkgs.callPackage ../pkgs/kata-runtime/package.nix { };
  kataConfig = "${kata}/share/defaults/kata-containers/configuration-qemu.toml";
  kataRs = pkgs.callPackage ../pkgs/kata-runtime-rs/package.nix { inherit (kata) kata-images; };

  # What `bring_up` applies, like `storageManifest`: a RuntimeClass per
  # handler, named after it.
  runtimeManifest = yaml.generate "vivarium-runtimes.yaml" {
    apiVersion = "v1";
    kind = "List";
    items = map (name: {
      apiVersion = "node.k8s.io/v1";
      kind = "RuntimeClass";
      metadata.name = name;
      handler = name;
    }) cfg.runtimes;
  };
in
{
  options.services.vivarium-k8s = {
    enable = lib.mkEnableOption "a kubeadm Kubernetes node";

    role = lib.mkOption {
      type = lib.types.enum [
        "control-plane"
        "worker"
      ];
      description = ''
        Whether this node runs the control plane.  The difference is
        small: a control plane gets the kubeadm init configuration and a
        tmpfs for etcd.  Both run the same kubelet and containerd, and
        either joins with `vivarium-k8s-join`: one control plane runs
        `kubeadm init`, and every other node joins it.
      '';
    };

    cluster = lib.mkOption {
      type = lib.types.strMatching "[a-z0-9]([-a-z0-9]*[a-z0-9])?";
      default = "kubernetes";
      example = "east";
      description = ''
        The cluster this node is part of. Nodes with the same name form one
        cluster, and a run can hold several: `vivarium_k8s.bring_up` brings
        up one cluster at a time. Also kubeadm's `clusterName`, so each
        cluster's admin kubeconfig names its own cluster. The default is
        kubeadm's own.
      '';
    };

    podSubnet = lib.mkOption {
      type = lib.types.str;
      default = "10.244.0.0/16";
      description = ''
        Addresses pods are given, from which kube-controller-manager
        hands each node a /24.  Nothing routes between those /24s by
        itself -- see `vivarium-k8s-cni`.
      '';
    };

    serviceSubnet = lib.mkOption {
      type = lib.types.str;
      default = "10.96.0.0/12";
      description = "Addresses ClusterIP Services are given.";
    };

    skipAddons = lib.mkOption {
      type = lib.types.listOf (
        lib.types.enum [
          "coredns"
          "kube-proxy"
        ]
      );
      default = [ ];
      example = [
        "coredns"
        "kube-proxy"
      ];
      description = ''
        Addons kubeadm should not install, as `skipPhases` entries.

        Both exist to serve Services: kube-proxy makes a ClusterIP reachable
        and CoreDNS resolves its name. A test that deploys no Service needs
        neither, and installing them is not free -- two more pods on a guest
        that has one CPU, and a CoreDNS that spends the whole run timing out
        against an upstream resolver a build sandbox cannot reach, several
        lines per second.

        Keep this in step with `bring_up`'s `addons` argument in
        `vivarium_k8s`. Waiting for a pod kubeadm was told not to
        create hangs until the deadline; not waiting for one that does exist
        lets a test run before cluster DNS answers.
      '';
    };

    featureGates = lib.mkOption {
      type = lib.types.attrsOf lib.types.bool;
      default = { };
      example = {
        CgroupOptions = true;
      };
      description = ''
        Feature gates for kube-apiserver, kube-controller-manager,
        kube-scheduler and kubelet, as `Name = true|false`.

        Empty writes nothing, so a test that names no gate is unchanged.
        kubelet reads them from its KubeletConfiguration, which kubeadm also
        stores for the workers to fetch, so one entry reaches every node.
      '';
    };

    extraArgs = lib.genAttrs controlPlaneComponents (
      name:
      lib.mkOption {
        type = lib.types.attrsOf lib.types.str;
        default = { };
        example = lib.optionalAttrs (name == "controllerManager") { allocate-node-cidrs = "false"; };
        description = ''
          Flags for ${name}, as kubeadm's ClusterConfiguration
          `${name}.extraArgs` takes them: `name = "value"`, no dashes.

          kubeadm validates the configuration against these, not against
          the static pod: `controllerManager.allocate-node-cidrs = "false"`
          is what lets a pod subnet be smaller than the node mask. Empty
          writes nothing, so a kept cluster's configuration is unchanged.
        '';
      }
    );

    kubeletSettings = lib.mkOption {
      type = lib.types.attrsOf lib.types.anything;
      default = { };
      example = {
        nodeLeaseDurationSeconds = 8;
      };
      description = ''
        Extra KubeletConfiguration fields, over the ones this module sets.
        `nodeLeaseDurationSeconds = 8` makes kubelet renew its Lease every
        2 s instead of 10 s, for a test that waits on a renewal.
      '';
    };

    nri = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Enable containerd's NRI plugin.

        NRI lets a plugin change a container's OCI spec between the moment
        kubelet asks for the container and the moment runc starts it --
        adding a mount, for instance. containerd ships it disabled.

        A plugin that finds no socket at /var/run/nri waits for one and says
        nothing, so a test whose subject uses NRI has to turn this on, and
        the failure without it looks like a plugin that never ran.
      '';
    };

    cri = lib.mkOption {
      type = lib.types.enum [
        "containerd"
        "crio"
      ];
      default = "containerd";
      description = ''
        The container runtime kubelet talks to. Both run runc by default,
        load the same images and speak NRI when `nri` is on.
      '';
    };

    runtimes = lib.mkOption {
      type = lib.types.listOf (
        lib.types.enum [
          "crun"
          "youki"
          "runsc"
          "kata"
          "kata-rs"
        ]
      );
      default = [ ];
      example = [
        "crun"
        "runsc"
      ];
      description = ''
        OCI runtimes to offer beside runc, each as a containerd handler and
        a RuntimeClass of the same name. A pod picks one with
        `runtimeClassName`; a pod without one still gets runc.

        `runsc` is gVisor, and needs the QEMU backend and containerd: under
        UML its shim panics at start with "None of the address space sizes
        could be successfully mmaped", and under CRI-O no container runs.

        `kata` is Kata Containers, and needs `vivarium.nestedVirtualization`:
        it starts a VM per pod.

        `kata-rs` is Kata with its runtime in Rust, on containerd. It keeps
        the whole VM in the pod's cgroup, so the pod's limits hold for the
        VM too, and gives the VM its size at the start.
      '';
    };

    images = lib.mkOption {
      type = lib.types.enum [
        "nix"
        "pull"
      ];
      default = "nix";
      description = ''
        Where the node's container images come from.

        `nix` builds every image kubeadm needs out of nixpkgs, imports
        them into containerd before kubelet starts, and never contacts a
        registry.  That is what makes a cluster possible inside a build
        sandbox, which has no network at all.  It costs the rest of this
        module: the images are symlinks into `/nix/store`, so the store
        has to be mounted into the static pods, CoreDNS and kube-proxy,
        and `imagePullPolicy` has to be `Never` everywhere.

        `pull` does none of that.  kubeadm fetches the upstream images
        from `registry.k8s.io` the way it would on any machine, no patches
        are applied, and nothing is imported.  **It needs a network, so it
        only works outside a Nix build sandbox.**  Use it for a test whose
        subject is what a real cluster does with an unmodified node --
        anything that would otherwise pass because this module had already
        put `/nix` in every container.
      '';
    };

    imageTags = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      example = {
        etcd = "3.7.1-0";
        coredns = "v1.14.7";
      };
      description = ''
        Overrides for the etcd, CoreDNS and pause image tags kubeadm looks
        up, keyed `etcd`, `coredns` and `pause`.

        The defaults track the Kubernetes nixpkgs carries.  A node built
        from a different Kubernetes names different tags for etcd and
        CoreDNS, and an image tagged for the wrong one is a pod stuck in
        `ErrImagePull`; see `k8s-images.nix`.
      '';
    };

    extraImages = lib.mkOption {
      type = lib.types.listOf lib.types.path;
      default = [ ];
      example = lib.literalExpression "[ ./my-operator.tar.gz ]";
      description = ''
        More image tarballs to import into containerd at boot, beside the
        ones kubeadm needs.

        A test that deploys something of its own needs its images on the
        node before kubelet asks for them: there is no registry here, so a
        pod naming an image nobody imported sits in `ErrImagePull` until the
        test times out. Each entry is a docker-archive tarball, gzipped or
        not.

        The tag inside the tarball is what a pod has to ask for, and a pod
        using one has to say `imagePullPolicy: Never`.

        A tarball's layers are opaque to Nix's reference scanner, so it
        carries no references at all. Whatever the images point into the
        store has to be named separately, or a guest whose /nix/store is the
        build sandbox's will not have it -- see `vivarium.nixDatabase.extraRoots`
        below, which is how the images this module builds do it.
      '';
    };

    cni = lib.mkOption {
      type = lib.types.enum [
        "bridge"
        "external"
      ];
      default = "bridge";
      description = ''
        Who gives pods a network.

        `bridge` is `vivarium-k8s-cni`: `bring_up` writes each node's
        conflist from its podCIDR and routes the other nodes' pod subnets,
        IPv4 only. `external` leaves the pod network to a CNI the test
        deploys itself, such as Cilium: `bring_up` writes no conflist and
        does not wait for Ready nodes or cluster DNS, which cannot come up
        before that CNI does, and containerd also looks for CNI plugins in
        /opt/cni/bin, where such a CNI installs its own.
      '';
    };

    kubeadmPatches = lib.mkOption {
      type = lib.types.attrsOf lib.types.path;
      default = { };
      example = lib.literalExpression ''
        { "kube-apiserver1+json.json" = ./apiserver-args.json; }
      '';
      description = ''
        More kubeadm patches, keyed by file name: what kubeadm changes in
        the static pods and the CoreDNS Deployment it writes.

        The name is kubeadm's `<target>[suffix][+patchtype].<extension>`,
        and kubeadm applies a target's patches in name order. A `+json`
        patch can append to `command`; a strategic one replaces the whole
        list. Under `images = "nix"` this module writes
        `<target>+strategic.yaml` for the four static pods and
        `corednsdeployment`, so a patch of your own takes a suffix.
      '';
    };

    persistentVolumes = lib.mkOption {
      type = lib.types.ints.unsigned;
      default = 0;
      example = 1;
      description = ''
        How many PersistentVolumes this node offers, and whether the
        cluster gets a default StorageClass at all.

        Above zero, the node writes a StorageClass named `standard` and
        that many hostPath volumes to `/etc/vivarium-k8s/storage.yaml`,
        and `bring_up` applies every node's copy once the cluster is up.
        A chart that leaves `storageClassName` unset then binds, which is
        what a chart written for a cloud or for kind expects.

        Static volumes and no provisioner, on purpose. kind's `standard`
        is rancher's local-path-provisioner, which is an image on
        docker.io and a controller to keep working; these are a few lines
        of YAML, they need no network, and a pod cannot tell the
        difference -- both end up a directory on the node.

        The count is the pool. A claim past the last free volume stays
        Pending, because nothing here creates more.
      '';
    };

    package = lib.mkOption {
      type = lib.types.package;
      default = pkgs.kubernetes;
      defaultText = lib.literalExpression "pkgs.kubernetes";
      example = lib.literalExpression "(import kubernetes4nix { inherit pkgs; }).outputs.server.\"1.36.5\"";
      description = ''
        The Kubernetes this node runs: kubeadm, kubelet and the binaries in
        the control plane's and kube-proxy's images. The package needs
        `version` and `bin/` with `kubeadm`, `kubelet`, `kube-apiserver`,
        `kube-controller-manager`, `kube-scheduler` and `kube-proxy`. Set it
        on every node of a cluster.

        Another version names other etcd, CoreDNS and pause tags. The node
        build runs `kubeadm config images list` and fails with the tags it
        wants; set them in `imageTags`.
      '';
    };

    pausePackage = lib.mkOption {
      type = lib.types.package;
      default = cfg.package.pause or pkgs.kubernetes.pause;
      defaultText = lib.literalExpression "config.services.vivarium-k8s.package.pause or pkgs.kubernetes.pause";
      description = ''
        The pod sandbox's `pause`, as `bin/pause`. A Kubernetes built from
        source has it as an output; a release archive has none, and then
        nixpkgs' serves.
      '';
    };

    persist = lib.mkOption {
      type = lib.types.bool;
      default = false;
      description = ''
        Keep this node's cluster across the runs of a named environment
        (`vivarium up --name`). The node adds kubeadm's state to
        `vivarium.persist`: `/etc/kubernetes`, `/var/lib/kubelet` and the
        runtime's images, and on the control plane `/var/lib/etcd` on a
        disk and not on a tmpfs. With `persistentVolumes`, their directories
        too.

        `vivarium_k8s.bring_up` sees a kept cluster and does not run
        `kubeadm init` or `join` again. A run that is not an environment
        starts blank, as without this option, but etcd still writes to a
        disk.
      '';
    };

    controlPlaneEndpoint = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      example = "10.0.2.4:6443";
      description = ''
        The address every node reaches the API servers at, as `host:port`.
        kubeadm joins a second control plane only to a cluster made with
        one. `vivarium.recipes.kubernetes` sets it for a run with several
        control planes: the run's router balances it over them.
      '';
    };

    workloadImage = lib.mkOption {
      type = lib.types.str;
      readOnly = true;
      default = images.workloadImage;
      description = ''
        A busybox image preloaded on every node, for a test that needs
        something to schedule.  There is no registry behind it, so a pod
        using it has to set `imagePullPolicy: Never`.
      '';
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [
      {
        assertion = cfg.cni == "bridge" || cfg.cri == "containerd";
        message = "services.vivarium-k8s.cni = \"external\" adds /opt/cni/bin to containerd's plugin directories only; nothing here does the same for CRI-O.";
      }
      {
        assertion = lib.all (name: !storePatches ? ${name}) (lib.attrNames cfg.kubeadmPatches);
        message = "services.vivarium-k8s.kubeadmPatches: ${
          lib.concatStringsSep ", " (
            lib.filter (name: storePatches ? ${name}) (lib.attrNames cfg.kubeadmPatches)
          )
        } would replace the store mount this module patches in; add a suffix to the target.";
      }
      {
        assertion = !(lib.elem "runsc" cfg.runtimes && config.vivarium.backend == "uml");
        message = "services.vivarium-k8s.runtimes: runsc (gVisor) does not start under UML; use the qemu backend.";
      }
      {
        # Measured with CRI-O 1.36.5 and runsc 20260406, on a plain busybox
        # pod: with drop_infra_ctr the sandbox's runsc state never exists
        # ("cannot load sandbox"); without it, conmon never finds the exit
        # file and the container ends with exit code -1 and no output.
        assertion = !(lib.elem "runsc" cfg.runtimes && cfg.cri == "crio");
        message = "services.vivarium-k8s.runtimes: runsc (gVisor) does not run a container under CRI-O here; use cri = \"containerd\".";
      }
      {
        assertion =
          lib.any (name: lib.hasPrefix "kata" name) cfg.runtimes -> config.vivarium.nestedVirtualization;
        message = "services.vivarium-k8s.runtimes: kata starts a VM per pod and needs vivarium.nestedVirtualization.";
      }
      {
        assertion = lib.elem "kata-rs" cfg.runtimes -> cfg.cri == "containerd";
        message = "services.vivarium-k8s.runtimes: kata-rs is configured for containerd alone; use cri = \"containerd\".";
      }
      {
        assertion =
          config.vivarium.lan.address != null || (template && config.vivarium.lan.network != null);
        message = ''
          services.vivarium-k8s needs vivarium.lan.address (a template:
          vivarium.lan.network): every guest shares one address behind its
          relay, so a node with no segment of its own has no address to
          register with.
        '';
      }
      {
        # Each needs a fact an instance has only at run time: an etcd
        # member's address, a PersistentVolume's node, a disk kept by name.
        assertion = template -> (cfg.role == "worker" && cfg.persistentVolumes == 0 && !cfg.persist);
        message = "services.vivarium-k8s on a template: a node added at run time is a worker with no persistentVolumes and no persist.";
      }
    ];

    # ── the container runtime ──────────────────────────────────────

    virtualisation.containerd = lib.mkIf (cfg.cri == "containerd") {
      enable = true;
      settings = {
        # containerd 2.x still reads a version 2 file, by migrating it and
        # warning; saying 3 outright means the sections below land where
        # they are read rather than where they used to be.
        version = lib.mkForce 3;
        # nixpkgs' containerd module writes a version 2 default here,
        # `cni.bin_dir`, and containerd 2.4 honours it over `bin_dirs`
        # below: an external CNI's plugin in /opt/cni/bin was never found
        # ("failed to find plugin cilium-cni in path [<cni-plugins>/bin]").
        # Everything this file needs from that table it says in the
        # version 3 sections.
        plugins."io.containerd.grpc.v1.cri" = lib.mkForce { };
        plugins."io.containerd.cri.v1.runtime" = {
          containerd.runtimes = {
            runc.options.SystemdCgroup = true;
          }
          // lib.getAttrs cfg.runtimes runtimeHandlers;
          # No copy into /opt/cni/bin: nothing writes to these and the
          # store path is already on the node. An external CNI installs
          # its own plugin there, through a hostPath, and a node whose
          # containerd never looks there stays NotReady while the CNI's
          # pods report healthy.
          cni.bin_dirs = [
            "${pkgs.cni-plugins}/bin"
          ]
          ++ lib.optional (cfg.cni == "external") "/opt/cni/bin";
          cni.conf_dir = "/etc/cni/net.d";
        };
        # Said explicitly because containerd's default tracks containerd
        # releases and ours has to track kubeadm's: the two agree today,
        # and the day they do not, every pod sandbox fails to start over
        # an image nothing in this file mentions.
        plugins."io.containerd.cri.v1.images".pinned_images.sandbox = images.sandboxImage;
        # Off in containerd, and off here unless a test says otherwise --
        # see `services.vivarium-k8s.nri`.
        plugins."io.containerd.nri.v1.nri".disable = !cfg.nri;
      };
    };

    # containerd finds a shim, and the shim its runtime, on PATH.
    systemd.services.containerd.path = lib.mkIf (cfg.cri == "containerd") (
      lib.optional (lib.elem "runsc" cfg.runtimes) pkgs.gvisor
      ++ lib.optional (lib.elem "kata" cfg.runtimes) kata
    );

    /*
      containers/storage bind-mounts its overlay home onto itself as
      private. A kata shim copies the mount table when it starts, so every
      rootfs CRI-O mounts after that never reaches the shim: it sees an
      empty `merged`, creates mount points in it, and shares an empty rootfs
      into the VM. Measured with kata 3.32: "the file /bin/sh was not
      found", then CRI-O retrying "replacing mount point ... merged:
      directory not empty" for ever, and the agent dead after a container
      exits. containerd has no such bind; its shim mounts the rootfs.
    */
    virtualisation.containers.storage.settings.storage.options.overlay = lib.mkIf (
      cfg.cri == "crio" && lib.elem "kata" cfg.runtimes
    ) { skip_mount_home = "true"; };

    virtualisation.cri-o = lib.mkIf (cfg.cri == "crio") {
      enable = true;
      pauseImage = images.sandboxImage;
      # CRI-O runs this in place of the image's entrypoint, and its default
      # is upstream's `/pause`. Ours is where ./k8s-images.nix puts every
      # command.
      pauseCommand = "/usr/local/bin/pause";
      extraPackages = lib.optional (lib.elem "runsc" cfg.runtimes) pkgs.gvisor;
      settings.crio = {
        # runc, as under containerd. CRI-O's own default is crun, and a
        # test that compares the two CRIs should not also compare runtimes.
        runtime.default_runtime = "runc";
        runtime.runtimes = {
          runc = { };
        }
        // lib.genAttrs cfg.runtimes (_: { })
        // lib.optionalAttrs (lib.elem "runsc" cfg.runtimes) {
          runsc.runtime_root = "/run/runsc";
        }
        // lib.optionalAttrs (lib.elem "youki" cfg.runtimes) {
          youki.runtime_path = lib.getExe pkgs.youki;
        }
        // lib.optionalAttrs (lib.elem "kata" cfg.runtimes) {
          kata = {
            runtime_path = "${kata}/bin/containerd-shim-kata-v2";
            runtime_type = "vm";
            runtime_root = "/run/vc";
            runtime_config_path = kataConfig;
            privileged_without_host_devices = true;
          };
        };
        nri.enable_nri = cfg.nri;
        # The network `vivarium-k8s-cni` writes once the node's podCIDR is
        # known. Without a name, CRI-O takes NixOS's 99-loopback.conflist as
        # its network in the seconds before that, reports ready, and a pod
        # started then keeps 127.0.0.1 for its life (nixidae/nixidae#1877).
        network.cni_default_network = lib.mkIf (cfg.cni == "bridge") "uml";
        # CRI-O saves and restores the IRQ affinity mask at start, and the
        # UML kernel has no /proc/irq: CRI-O exits with "open
        # /proc/irq/default_smp_affinity: no such file or directory".
        runtime.irqbalance_config_restore_file = "disable";
      };
    };

    systemd.targets.vivarium-k8s-cri = {
      description = "The container runtime kubelet talks to";
      wantedBy = [ "multi-user.target" ];
      requires = [ cri.unit ];
      after = [ cri.unit ];
    };

    # ── the images, before anything wants them ─────────────────────

    /*
      What the images point at, and the tarballs, made dependencies of the
      run and registered in the guest, but not part of its system.

      The tarball itself does not count as one.  Its layers are gzipped,
      so the store paths inside are opaque to Nix's reference scanner and
      the tarball comes back with no references at all -- meaning nothing
      in this configuration otherwise asks for etcd, and a guest whose
      /nix/store is the build sandbox's would not have it.  The symlinks
      would dangle and runc would report an image that does not contain
      its own binary.

      Not `system.extraDependencies`: these are inputs of the run, not
      configuration of the host. In the toplevel's closure they cost every
      system switched to through a store that holds whole closures.
      Measured on nixkube's uml worker: 1.78 GiB of a 2.9 GiB system was
      tarballs.
    */
    vivarium.nixDatabase.extraRoots = map (path: "${path}") (
      lib.optionals (cfg.images == "nix") (images.runtimeInputs ++ [ images.tarball ]) ++ cfg.extraImages
    );

    # The boot ends after the import, which may take its whole limit on a
    # busy machine; the rest of the boot gets its usual time on top.
    vivarium.startupTimeout = lib.mkIf (cfg.images == "nix" || cfg.extraImages != [ ]) (
      lib.mkDefault (importWithin + 180)
    );

    # Also in "pull" mode when a test brings images of its own: a pulling
    # node still has no registry for those.
    systemd.services.k8s-load-images = lib.mkIf (cfg.images == "nix" || cfg.extraImages != [ ]) {
      description = "Import the kubeadm images into the container runtime";
      wantedBy = [ "multi-user.target" ];
      # Not `requires`, which would import again on every runtime restart:
      # the images stay on disk, and under CRI-O `podman load` stages about
      # 770M in /var/tmp. Measured on nixkube's node: free space fell to
      # 99M, and kubelet held a DiskPressure taint for five minutes.
      wants = [ "vivarium-k8s-cri.target" ];
      after = [ "vivarium-k8s-cri.target" ];
      before = [ "kubelet.service" ];
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        TimeoutStartSec = importWithin;
        # Fast, because the images are symlink farms: the only real bytes
        # here are the pause image's own closure.
        ExecStart = lib.escapeShellArgs (
          [ (lib.getExe importImages) ]
          ++ map (path: builtins.unsafeDiscardStringContext "${path}") (
            lib.optional (cfg.images == "nix") images.tarball ++ cfg.extraImages
          )
        );
      };
    };

    # ── kubelet ────────────────────────────────────────────────────

    # kubeadm writes /var/lib/kubelet/config.yaml and kubeadm-flags.env,
    # so the unit does nothing until it has been run.  NixOS's own
    # services.kubernetes.kubelet is not this: it configures a node
    # itself, from Nix, which is the opposite of what a kubeadm test is
    # trying to exercise.
    systemd.services.kubelet = {
      description = "kubelet, the Kubernetes node agent";
      wantedBy = [ "multi-user.target" ];
      after = [
        "vivarium-k8s-cri.target"
        "k8s-load-images.service"
      ];
      wants = [ "vivarium-k8s-cri.target" ];
      unitConfig.ConditionPathExists = "/var/lib/kubelet/config.yaml";
      path = with pkgs; [
        util-linux
        iproute2
        iptables
        ethtool
        socat
        conntrack-tools
      ];
      environment = {
        KUBELET_KUBECONFIG_ARGS =
          "--bootstrap-kubeconfig=/etc/kubernetes/bootstrap-kubelet.conf"
          + " --kubeconfig=/etc/kubernetes/kubelet.conf";
        KUBELET_CONFIG_ARGS = "--config=/var/lib/kubelet/config.yaml";
        KUBELET_EXTRA_ARGS = lib.optionalString (!template) "--node-ip=${nodeIp}";
      };
      serviceConfig = {
        EnvironmentFile = [ "-/var/lib/kubelet/kubeadm-flags.env" ];
        ExecStart =
          "${lib.getExe' kubernetes "kubelet"} $KUBELET_KUBECONFIG_ARGS"
          + " $KUBELET_CONFIG_ARGS $KUBELET_KUBEADM_ARGS $KUBELET_EXTRA_ARGS";
        Restart = "always";
        RestartSec = 5;
        LimitNOFILE = 1048576;
        TasksMax = "infinity";
      };
    };

    # ── the node itself ────────────────────────────────────────────

    /*
      The module the sysctls below are settings of.

      The UML kernel is built with br_netfilter in it, so under UML this
      is already there and asking for it costs nothing. The stock NixOS
      kernel a QEMU guest boots has it as a module, and nothing else on
      the node loads it -- `boot.kernel.sysctl` then writes
      `net.bridge.bridge-nf-call-iptables` into a `/proc` that has no such
      key, and the setting is quietly not applied.

      What that looks like is the failure the sysctls exist to prevent,
      only harder to find: on a single-node cluster every pod is on one
      bridge, so *every* ClusterIP is unreachable from every pod, and
      CoreDNS answers nothing. Measured -- a pod could reach 1.1.1.1 over
      HTTP and could not reach 10.96.0.10 at all, which reads as broken
      DNS rather than as an unloaded module.
    */
    # kata's agent talks to its VM over vsock.
    boot.kernelModules = [
      "br_netfilter"
    ]
    ++ lib.optional (lib.any (name: lib.hasPrefix "kata" name) cfg.runtimes) "vhost_vsock";
    # Checked on the host only for a container guest, which runs on the
    # host's kernel. br_netfilter: no use loads it, so a container guest
    # cannot. The probes use what the node uses, and load what it would.
    vivarium.needs = {
      br-netfilter = {
        on = "kernel";
        kind = "path";
        path = "/proc/sys/net/bridge/bridge-nf-call-iptables";
        why = "without br_netfilter, kube-proxy's rules never see traffic between pods on one node, and every ClusterIP is unreachable";
        remedy = "load br_netfilter on the host (modprobe br_netfilter)";
      };
      kube-proxy-masquerade = {
        on = "kernel";
        kind = "probe";
        command = [
          (lib.getExe' pkgs.iptables "iptables")
          "-t"
          "nat"
          "-A"
          "POSTROUTING"
          "-j"
          "MASQUERADE"
        ];
        why = "kube-proxy (iptables mode) masquerades Service traffic in the nat table";
        remedy = "a host kernel with nf_tables, NAT and masquerading (CONFIG_NF_TABLES, CONFIG_NF_NAT, CONFIG_NFT_MASQ)";
      };
    }
    // lib.optionalAttrs (cfg.cni == "bridge") {
      cni-bridge = {
        on = "kernel";
        kind = "probe";
        command = [
          (lib.getExe' pkgs.iproute2 "ip")
          "link"
          "add"
          "vivarium-probe"
          "type"
          "bridge"
        ];
        why = "the bridge CNI plugin puts each node's pods on a bridge";
        remedy = "a host kernel with bridging (CONFIG_BRIDGE)";
      };
    };

    /*
      Leave a veth's MAC where CNI put it.

      udev's default `.link` gives every new interface a persistent MAC,
      and the bridge plugin records the one it created. CRI-O runs CNI
      CHECK on the pod's network, which compares the two, and every pod
      sandbox failed with "Interface vethXXXX Mac doesn't match". containerd
      never runs CHECK, so it never saw this. Measured: addr_assign_type 3
      on each veth, and the stuck pod started once this file was in place.
    */
    systemd.network.links."05-cni-veth" = {
      matchConfig.Driver = "veth";
      linkConfig.MACAddressPolicy = "none";
    };

    boot.kernel.sysctl = {
      # Traffic between pods on one node crosses the CNI bridge, and
      # without these kube-proxy's rules never see it -- so a Service
      # works from one node and not from the pod next to it.
      "net.bridge.bridge-nf-call-iptables" = 1;
      "net.bridge.bridge-nf-call-ip6tables" = 1;
      "net.ipv4.ip_forward" = 1;
      # kubeadm's preflight refuses an IPv6 or dual-stack node without
      # these ("/proc/sys/net/ipv6/conf/default/forwarding contents are
      # not set to 1"), and pod traffic needs them as IPv4 needs the line
      # above.
      "net.ipv6.conf.all.forwarding" = 1;
      "net.ipv6.conf.default.forwarding" = 1;
      # Go runtimes reserve far more address space than they touch, which
      # on a 1 GB guest the default heuristic refuses.
      "vm.overcommit_memory" = 1;
    };

    # vivarium's own files stay out of /etc/kubernetes, which is kubeadm's:
    # an environment keeps that directory across runs (`persist`), and a
    # kept one would hide these.
    environment.etc =
      lib.optionalAttrs (cfg.persistentVolumes > 0) {
        # Where `provision_storage` looks.  A node with no volumes writes no
        # file and the runner applies nothing, so storage is one knob and not
        # two -- unlike `skipAddons`, which a test has to repeat in `addons`.
        "vivarium-k8s/storage.yaml".source = storageManifest;
      }
      // lib.optionalAttrs (cfg.cri == "crio") {
        # CRI-O's own bridge sorts before `10-vivarium.conflist` and would win. The
        # pod network is `vivarium-k8s-cni`'s, whichever CRI runs.
        "cni/net.d/10-crio-bridge.conflist".enable = false;
      }
      // lib.optionalAttrs (cfg.runtimes != [ ]) {
        # Where `provision_runtimes` looks, on the same terms.
        "vivarium-k8s/runtimes.yaml".source = runtimeManifest;
      }
      // {
        # What every pod gets as its /etc/resolv.conf, and what CoreDNS
        # forwards to.  A sandboxed guest can reach no resolver at all, but
        # CoreDNS refuses to start against a file that names none -- so
        # this names one that is guaranteed both to parse and to go
        # nowhere.  Nothing in a test needs a name from outside the
        # cluster; cluster.local is served locally.
        "vivarium-k8s/resolv.conf".text = ''
          # RFC 5737 TEST-NET-1: unroutable on purpose.
          nameserver 192.0.2.1
        '';

        # Over CRI-O's own, which names its socket and none of the timeout.
        "crictl.yaml".text = lib.mkForce ''
          runtime-endpoint: ${criSocket}
          image-endpoint: ${criSocket}
          timeout: 60
        '';
      }
      // lib.optionalAttrs (cfg.role == "control-plane") {
        "vivarium-k8s/kubeadm-config.yaml".source = kubeadmConfig;
      };

    # Each node build asks this kubeadm which images it wants: a version
    # whose etcd or CoreDNS tag differs fails here, not as ImagePullBackOff.
    system.checks = [ images.check ];

    environment.systemPackages = [
      kubernetes
      pkgs.cri-tools
      pkgs.cni-plugins
      pkgs.iproute2
      pkgs.conntrack-tools
      pkgs.ethtool
      pkgs.socat
      pkgs.ipset
      cniSetup
      importImages
      joinNode
    ];

    # ── control plane ──────────────────────────────────────────────

    # etcd on a UML block device spends its life apologising for fsync
    # latency.  A test cluster has nothing to lose across a reboot, and
    # the whole keyspace fits in a few tens of megabytes.
    fileSystems = lib.mkIf (cfg.role == "control-plane" && !cfg.persist) {
      "/var/lib/etcd" = {
        device = "tmpfs";
        fsType = "tmpfs";
        options = [
          "size=512m"
          "mode=0700"
        ];
      };
    };

    /*
      For `check-k8s-config`, which runs kubeadm's own validator over
      these.

      Worth its own derivation: kubeadm rejects unknown fields, and the
      config API is versioned, so a nixpkgs bump that retires v1beta4
      shows up here in seconds rather than as an `unknown API version`
      thirty minutes into the cluster test.  The join config takes a
      cluster's values, so the check gives it well-formed ones -- only
      the shape is under test.
    */
    system.build.kubeadmConfigs =
      let
        join =
          controlPlane:
          joinConfig {
            inherit controlPlane;
            endpoint = hostPort advertiseAddress 6443;
            token = "abcdef.0123456789abcdef";
            hash = "sha256:${lib.concatStrings (lib.genList (_: "00") 32)}";
          };
      in
      {
        init = kubeadmConfig;
        join = join false;
        joinControlPlane = join true;
      };

    vivarium.persist = lib.mkIf cfg.persist (
      [
        "/etc/kubernetes"
        "/var/lib/kubelet"
      ]
      ++ lib.optional (cfg.role == "control-plane") "/var/lib/etcd"
      ++ lib.optional (cfg.persistentVolumes > 0) storageRoot
      # The runtime's images, as a node keeps them across a reboot: an
      # image `vivarium load` imported is there for the kept Deployment.
      ++ [ criImages.store ]
    );

    # So a test can say `kubectl get nodes` rather than carrying the
    # kubeconfig through every command.  Commands from the host run as
    # children of the agent, and systemd units do not read /etc/profile.
    systemd.services.vivarium-agent.environment.KUBECONFIG = lib.mkIf (
      cfg.role == "control-plane"
    ) "/etc/kubernetes/admin.conf";

    # The API server on the host, for `<out>/access/kubeconfig`
    # (`vivarium_k8s.host_kubeconfig`). The runner picks the host port: a
    # host that runs a cluster of its own listens on *:6443, which takes
    # 6443 on every loopback address (measured on dynhetz).
    vivarium.inbound = lib.mkIf (cfg.role == "control-plane") (
      lib.mkDefault [
        { guest = config.vivarium.sshPort; }
        { guest = 6443; }
      ]
    );
  };
}
