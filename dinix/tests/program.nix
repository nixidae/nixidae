# A container with `program` set: dinix-boot as PID 1 for one program, no
# dinit. tests/program.py runs it under podman.
{ pkgs, ... }:
let
  # What it does comes from PROGRAM_MODE in the container's environment, so
  # one image answers every claim.
  subject = pkgs.writeShellScript "dinix-program-subject" ''
    case "''${PROGRAM_MODE:-}" in
      status)
        # The argument as dinix-boot handed it over, the directory as it made
        # it, then a status dinit would have turned into 0.
        printf 'argument[%s]\n' "$1"
        printf 'state[%s]\n' "$(${pkgs.coreutils}/bin/stat --format '%a %u:%g' /run/state)"
        exit 7
        ;;
      orphan)
        # The outer subshell exits at once, so the inner one is reparented to
        # PID 1. It ends after the exec below, when no shell is left to reap
        # it, and stays a zombie unless PID 1 reaps it.
        ( ( ${pkgs.coreutils}/bin/sleep 2; echo orphan-ended ) & )
        exec ${pkgs.coreutils}/bin/sleep 600
        ;;
      *)
        # Ended by SIGTERM, which reaches it only if PID 1 passes it on.
        ${pkgs.coreutils}/bin/sleep 600
        ;;
    esac
  '';
in
{
  name = "dinix-program";

  # The literal dollar sign checks that the spec's own `$NAME` substitution
  # leaves an argument alone.
  program = [
    "${subject}"
    "cost $HOME"
  ];

  # The two dinix-init steps a container leans on most: a directory with an
  # owner on a tmpfs, and a volume that has to be there.
  dirs.state = {
    path = "/run/state";
    mode = "0750";
    uid = 1000;
    gid = 1000;
  };
  mustExist."/data".kind = "dir";
}
