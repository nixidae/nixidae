/*
  A krun guest reads more of its store than the DAX window holds, while
  other processes keep pages of it mapped. `pkgs/fuse-dax` holds the two
  fixes that this needs, and a new kernel can take either away.
*/
{ mkTest, pkgs, ... }:
let
  # Sparse, so it costs no disk. `preferLocalBuild`, because a NAR of it
  # is all zeros at full size. 2 MiB is one range of the window. Many
  # files, because a read of one file takes back ranges of that same file
  # and never waits for the worker. Each has its own content, because the
  # store makes equal files hard links to one inode.
  files =
    name: count:
    pkgs.runCommand name
      {
        preferLocalBuild = true;
        allowSubstitutes = false;
      }
      ''
        mkdir $out
        for number in $(seq ${toString count}); do
          echo "${name} $number" > $out/$number
        done
        truncate --size=2M $out/*
      '';
in
mkTest {
  name = "dax";
  backend = "krun";
  phases.test = {
    script = ../dax.py;
    after = [ "boot" ];
  };
  nodes.node.environment = {
    etc = {
      # 256 ranges are the window (`DAX_WINDOW` in `backends/krun.py`).
      "dax/read".source = files "dax-read" 600;
      "dax/hold".source = files "dax-hold" 16;
      "dax/hold.py".source = ../dax-hold.py;
    };
    systemPackages = [ pkgs.python3 ];
  };
}
