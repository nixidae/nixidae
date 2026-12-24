# That every CI `uses:` reference is pinned to a commit SHA, not a branch or a
# floating tag. A mutable ref lets the action's owner change what runs under
# the repository's secrets. ci-pins.py says how. nixidae/security#43.
{
  lib,
  runCommand,
  python3,
  sources,
}:
let
  members = lib.attrNames (import ./members.nix);
in
runCommand "nixidae-ci-pins" { nativeBuildInputs = [ python3 ]; } ''
  python3 ${./ci-pins.py} \
    WORKFLOWS=${../.github/workflows} \
    ${lib.escapeShellArgs (map (name: "${name}=${sources.${name}}") members)}
  touch $out
''
