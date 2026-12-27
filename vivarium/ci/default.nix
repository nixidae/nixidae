# The CI of ./workflows.nix, as values: the workflows, and the attributes
# their jobs build.
#
# nixidae renders each workflow to `.github/workflows/vivarium-<name>.yml`, with
# vivarium as the working directory of every step, and checks the committed
# file against the value. Tests run only in nixidae. nixidae/nixidae#4.
{ lib }:
import ./workflows.nix { inherit lib; }
