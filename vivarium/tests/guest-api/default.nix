# Do `vm.units`, `vm.files`, `vm.net` and `vm.proc` say what a real guest's
# systemd, files and kernel say?
{ mkTest, pkgs, ... }:
mkTest {
  name = "guest-api";
  backend = "qemu";
  segments.lab = { };
  nodes.one = {
    vivarium.lan = {
      network = "lab";
      address = "10.77.0.1/24";
    };
    environment.systemPackages = [ pkgs.socat ];
    networking.firewall.enable = false;
    users.users.tester.isNormalUser = true;
    systemd.services.refuses = {
      serviceConfig = {
        Type = "oneshot";
        ExecStart = "${pkgs.coreutils}/bin/false";
      };
    };
    systemd.services.web.serviceConfig.ExecStart = "${pkgs.busybox}/bin/httpd -f -p 8080 -h /srv/www";
    systemd.services.slow = {
      serviceConfig = {
        Type = "oneshot";
        RemainAfterExit = true;
        ExecStart = "${pkgs.coreutils}/bin/sleep 2";
      };
    };
  };
  nodes.two.vivarium.lan = {
    network = "lab";
    address = "10.77.0.2/24";
  };
  phases.units = {
    script = ../phases/guest-units.py;
    after = [ "boot" ];
  };
  phases.files = {
    script = ../phases/guest-files.py;
    after = [ "units" ];
  };
  phases.net = {
    script = ../phases/guest-net.py;
    after = [ "files" ];
  };
  phases.proc = {
    script = ../phases/guest-proc.py;
    after = [ "net" ];
  };
}
