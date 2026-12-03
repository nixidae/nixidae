# examples/routeros-lab: a RouterOS teaching lab with out-of-band management.
{
  lib,
  hostPkgs,
  mkTest,
  vivarium,
  images,
  ...
}:
import ../../examples/routeros-lab {
  inherit
    mkTest
    lib
    vivarium
    images
    hostPkgs
    ;
}
