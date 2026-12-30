/*
  Does a guest draw on the host's GPU, and can a test see it?

  weston draws with OpenGL and takes the pictures. By hand: `byHand` in
  ci/workflows.nix says why.
*/
{ mkTest, lib, ... }:
mkTest {
  name = "gpu";
  phases.gpu = {
    script = ../phases/gpu.py;
    after = [ "boot" ];
  };
  nodes.desk =
    { pkgs, ... }:
    let
      take = pkgs.writeShellApplication {
        name = "take-screen";
        runtimeInputs = [
          pkgs.weston
          pkgs.imagemagick
        ];
        text = ''
          work=$(mktemp -d)
          trap 'rm -rf "$work"' EXIT
          cd "$work"
          XDG_RUNTIME_DIR=/run/weston WAYLAND_DISPLAY=wayland-1 weston-screenshooter
          magick wayland-screenshot-*.png -depth 8 "ppm:$1"
        '';
      };
    in
    {
      vivarium.backend = "qemu";
      vivarium.display = {
        enable = true;
        gpu = true;
        capture = [ (lib.getExe take) ];
      };
      environment.systemPackages = [
        pkgs.mesa-demos
        pkgs.weston
      ];
      # A plain screen: tesseract spent minutes on the default pattern.
      environment.etc."weston.ini".text = ''
        [shell]
        background-color=0xff000000
        panel-position=none
      '';
      environment.etc.answer = {
        mode = "0755";
        text = ''
          #!${pkgs.runtimeShell}
          echo answer $((40+2))
          exec sleep infinity
        '';
      };
      systemd.services.weston = {
        wantedBy = [ "multi-user.target" ];
        environment.XDG_RUNTIME_DIR = "/run/weston";
        serviceConfig = {
          RuntimeDirectory = "weston";
          RuntimeDirectoryMode = "0700";
          ExecStart = "${lib.getExe' pkgs.weston "weston"} --backend=drm --renderer=gl --debug --socket=wayland-1 --continue-without-input --config=/etc/weston.ini";
        };
      };
      services.seatd.enable = true;
    };
}
