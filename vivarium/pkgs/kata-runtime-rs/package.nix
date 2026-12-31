/*
  Kata Containers' runtime in Rust, for QEMU alone.

  Unlike the one in Go (../kata-runtime) its defaults keep the whole VM in
  the pod's cgroup and give it its size at the start:
  `sandbox_cgroup_only` and `static_sandbox_resource_mgmt` are true.
*/
{
  aws-lc,
  fetchFromGitHub,
  kata-images,
  lib,
  pkg-config,
  protobuf,
  qemu_kvm,
  rustPlatform,
  stdenv,
  virtiofsd,
}:

rustPlatform.buildRustPackage (finalAttrs: {
  pname = "kata-runtime-rs";
  version = "4.5.0";

  __structuredAttrs = true;
  strictDeps = true;

  src = fetchFromGitHub {
    owner = "kata-containers";
    repo = "kata-containers";
    tag = finalAttrs.version;
    hash = "sha256-l/CPjZ5MoHQApnSienBuGBC5rXcTZsa5RQNUZ9Xacp0=";
  };

  cargoHash = "sha256-CnCqw9yE+8iog9aMmq2HjV7flcU1CX7N6Q6uQUZkfsI=";

  nativeBuildInputs = [
    pkg-config
    protobuf
  ];
  buildInputs = [ aws-lc ];

  # One workspace holds the agent, Dragonball and the tools as well.
  buildAndTestSubdir = "src/runtime-rs";
  buildNoDefaultFeatures = true;
  buildFeatures = [ "qemu" ];
  cargoBuildFlags = [ "--bin=containerd-shim-kata-v2" ];

  makeFlags = [
    "LIBC=gnu"
    "RUNTIME_RS_BACKENDS=qemu"
    "PREFIX=${placeholder "out"}"
    "BINDIR=${placeholder "out"}/bin"
    "PKGDATADIR=${kata-images}/share/kata-containers"
    "QEMUPATH=${lib.getExe' qemu_kvm "qemu-system-${stdenv.hostPlatform.qemuArch}"}"
    "DEFVIRTIOFSDAEMON=${lib.getExe virtiofsd}"
  ];

  # The Makefile fills in what the shim and its configuration name.
  preBuild = ''
    make -C src/runtime-rs "''${makeFlags[@]}" \
      crates/shim/src/config.rs config/configuration-qemu-runtime-rs.toml
  '';

  # They need root and /dev/kvm.
  doCheck = false;

  postInstall = ''
    install -Dm644 src/runtime-rs/config/configuration-qemu-runtime-rs.toml \
      -t $out/share/defaults/kata-containers/runtime-rs
  '';

  # A path that the Makefile did not take from here is not in the store.
  doInstallCheck = true;
  installCheckPhase = ''
    runHook preInstallCheck
    config=$out/share/defaults/kata-containers/runtime-rs/configuration-qemu-runtime-rs.toml
    for key in path kernel image virtio_fs_daemon; do
      file=$(sed -n "s/^$key = \"\(.*\)\"/\1/p" $config)
      test -e "$file" || { echo "$key: no file $file"; exit 1; }
    done
    grep -qx 'sandbox_cgroup_only = true' $config
    grep -qx 'static_sandbox_resource_mgmt = true' $config
    runHook postInstallCheck
  '';

  meta = {
    description = "Runtime that gives each pod a virtual machine of its own";
    homepage = "https://github.com/kata-containers/kata-containers";
    changelog = "https://github.com/kata-containers/kata-containers/releases/tag/${finalAttrs.version}";
    license = lib.licenses.asl20;
    mainProgram = "containerd-shim-kata-v2";
    platforms = [
      "x86_64-linux"
      "aarch64-linux"
    ];
  };
})
