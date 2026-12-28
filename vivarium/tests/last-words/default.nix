/*
  Does the host get what a guest logged while it powered itself off?
  nixidae/nixidae#2380.

  A unit takes two seconds to stop, then logs its last lines, and the
  stream stops right after it. So the stream must outlive the other
  units, and must ask for the rest: journald tells of new lines some
  0.4 s late. Without either, all 50 lines are lost on each guest.
  See tests/checks/last_words.py. `leap` and `vyos` have the units of
  modules/foreign-units.nix, and a journald older than the stream's
  journalctl.
*/
{
  pkgs,
  vivarium,
  mkTest,
  images,
  checkScript,
  ...
}:
let
  run = mkTest {
    name = "last-words";
    nodes = {
      nixos = { };
      leap = {
        imports = [ vivarium.kinds.image ];
        vivarium.image = images.opensuse-leap-16_0;
        vivarium.memory = "1024M";
      };
      vyos = {
        imports = [ vivarium.kinds.vyos ];
        vivarium.vyos = images.vyos-rolling // {
          config = ''
            interfaces {
                loopback lo {
                }
            }
            system {
                host-name "vyos"
            }
          '';
        };
        vivarium.memory = "1024M";
      };
    };
    phases.off = {
      script = ../phases/last-words.py;
      after = [ "boot" ];
    };
  };
in
pkgs.runCommand "vivarium-check-last-words" { passthru.session = run; } ''
  ${pkgs.python3.interpreter} ${checkScript "last_words.py"} ${run.attempt} nixos leap vyos
  touch $out
''
