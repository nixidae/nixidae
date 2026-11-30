/*
  What `vivarium.persist` refuses at evaluation: an `environment.etc` file
  under a kept path, which the bind mount hides at boot. Each accepted
  case is the control: the same guest evaluates with the fault taken out.
*/
{
  lib,
  pkgs,
  mkTest,
  ...
}:
let
  evaluates =
    name: test:
    (builtins.tryEval (builtins.deepSeq (mkTest (test // { inherit name; })).spec.drvPath true))
    .success;

  guest = node: { nodes.a = node; };

  cases = {
    "a file beside the kept path" = {
      accepted = true;
      test = guest {
        vivarium.persist = [ "/etc/kubernetes" ];
        environment.etc."vivlab/authn/authentication.yaml".text = "{}";
      };
    };
    "a file under the kept path" = {
      accepted = false;
      test = guest {
        vivarium.persist = [ "/etc/kubernetes" ];
        environment.etc."kubernetes/authn/authentication.yaml".text = "{}";
      };
    };
    "the kept path itself" = {
      accepted = false;
      test = guest {
        vivarium.persist = [ "/etc/kubernetes" ];
        environment.etc.kubernetes.source = pkgs.emptyDirectory;
      };
    };
    "a sibling with the kept path as its prefix" = {
      accepted = true;
      test = guest {
        vivarium.persist = [ "/etc/kubernetes" ];
        environment.etc."kubernetes-extra/a".text = "{}";
      };
    };
    "a disabled file under the kept path" = {
      accepted = true;
      test = guest {
        vivarium.persist = [ "/etc/kubernetes" ];
        environment.etc."kubernetes/a" = {
          text = "{}";
          enable = false;
        };
      };
    };
  };

  wrong = lib.filterAttrs (_: case: evaluates "persist-refusal" case.test != case.accepted) cases;
in
pkgs.runCommand "persist-refusals" { } ''
  ${lib.concatMapStringsSep "\n" (name: ''
    echo "persist-refusals: ${name}: ${
      if cases.${name}.accepted then "refused, but it is valid" else "accepted, but it is not valid"
    }" >&2
  '') (lib.attrNames wrong)}
  ${if wrong == { } then "touch $out" else "exit 1"}
''
