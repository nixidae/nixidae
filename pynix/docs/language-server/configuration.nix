# pynix-lsp: moduleEntry = import <nixpkgs/nixos/lib/eval-config.nix> { modules = [ ./configuration.nix ]; }
{ config, pkgs, ... }:
{
  boot.isContainer = true;
  system.stateVersion = "26.11";

  services.nginx.enable = true;
  services.nginx.virtualHosts."example.org".root = "/var/www";

  environment.systemPackages = [ pkgs.hello ];
}
