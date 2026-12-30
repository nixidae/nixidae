/*
  The guest kernel that libkrun bundles, for a guest with no kernel of its
  own: pynixd's build VM. libkrun 2.0 loads only ABI 6 of it, so this moves
  with `../libkrun`. nixpkgs has ABI 5.

  `kernelSrc` is the tag that the Makefile names (`KERNEL_TAG`). Its rule
  clones that tag into a directory, and an existing directory stops it.
*/
{
  lib,
  stdenv,
  libkrunfw,
  fetchFromGitHub,
}:
libkrunfw.overrideAttrs (
  finalAttrs: old: {
    version = "6.1.1";

    src = fetchFromGitHub {
      owner = "libkrun";
      repo = "libkrunfw";
      tag = "v${finalAttrs.version}";
      hash = "sha256-yn67EBR65m6ta/qKT2eqZP9GwN39HNI9nvqM01VhnXU=";
    };

    kernelVersion = "7.3.8";
    kernelSrc = fetchFromGitHub {
      owner = "libkrun";
      repo = "linux";
      tag = "v${finalAttrs.version}-${finalAttrs.kernelVersion}";
      hash = "sha256-zmSxzCzw4KRLbbFr2miH65eb8klJqHRmYJjqBpfmPJ0=";
    };

    postPatch = ''
      kernel=linux-v${finalAttrs.version}-${finalAttrs.kernelVersion}
      grep -qx 'KERNEL_VERSION = ${finalAttrs.kernelVersion}' Makefile
      cp -r $kernelSrc $kernel
      chmod -R u+w $kernel
      cp config-libkrunfw_${stdenv.hostPlatform.uname.processor} $kernel/.config
      patchShebangs $kernel/scripts
    '';

    # The host can run the same release. A guest that names its own kernel shows
    # which of the two a build ran on; pynixd's tests of the build VM read it.
    preBuild = ''
      $kernel/scripts/config --file $kernel/.config --set-str LOCALVERSION -libkrunfw --disable LOCALVERSION_AUTO
      make -C $kernel olddefconfig
    '';

    postInstall =
      (old.postInstall or "")
      + lib.optionalString stdenv.hostPlatform.isAarch64 ''
        # The bundled kernel as a file, for a macOS host's `--kernel`.
        install -D -m 444 $kernel/arch/arm64/boot/Image $out/share/libkrunfw/Image
      '';
  }
)
