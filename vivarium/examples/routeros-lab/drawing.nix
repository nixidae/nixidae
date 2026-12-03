# The drawing, built from topology.nix: topology.dot, .svg and .png.
#   nix build --file . examples.routeros-lab.drawing
{
  lib,
  runCommand,
  writeText,
  graphviz,
}:
let
  dot = writeText "topology.dot" (import ./render.nix { inherit lib; }).dot;
in
runCommand "routeros-lab-drawing" { nativeBuildInputs = [ graphviz ]; } ''
  mkdir $out
  cp ${dot} $out/topology.dot
  dot -Tsvg ${dot} -o $out/topology.svg
  dot -Tpng ${dot} -o $out/topology.png
''
