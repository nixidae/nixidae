{
  pkgs ? import <nixpkgs> { },
}:
import (builtins.fetchTarball "https://github.com/nixidae/dinix/archive/main.tar.gz") {
  inherit pkgs;
  modules = [
    (
      { pkgs, lib, ... }:
      {
        services.web = {
          type = "process";
          command = "${lib.getExe pkgs.darkhttpd} ${pkgs.writeTextDir "index.html" "Hello World"} --port 8080";
          depends-on = [ "prepare" ];
          # dinit starts this service, and exits when it stops.
          dinix.critical = true;
        };
        # Runs once, before `web` starts.
        services.prepare = {
          type = "scripted";
          command = pkgs.writeShellScript "prepare" "echo ready";
          restart = false;
        };
      }
    )
  ];
}
