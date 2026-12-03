/*
  topology.dot, drawn from topology.nix. After a change to topology.nix,
  from the `vivarium` directory:

    nix eval --raw --file examples/routeros-lab/dot.nix > examples/routeros-lab/topology.dot
*/
(import ./render.nix { lib = import ((import ../../nix/sources.nix).nixpkgs + "/lib"); }).dot
