/*
  What `vivarium.uplink.link` and `interfaces.<name>.link` refuse at
  evaluation (nixidae/nixidae#1691): a value tc would refuse at boot, and
  a link nothing would shape. Each accepted case is the control: the same
  run evaluates with the fault taken out.
*/
{
  lib,
  pkgs,
  mkTest,
  vivarium,
  ...
}:
let
  evaluates =
    name: test:
    (builtins.tryEval (builtins.deepSeq (mkTest (test // { inherit name; })).spec.drvPath true))
    .success;

  behindRouter = nodes: {
    router.enable = true;
    inherit nodes;
  };
  dinix = link: {
    imports = [
      vivarium.kinds.dinix
      link
    ];
    vivarium.dinix = { };
    vivarium.backend = "krun";
    vivarium.uplink.proxy = "router";
    vivarium.lan = {
      network = "slow";
      address = "10.120.0.1/24";
    };
  };

  cases = {
    "a delay tc reads" = {
      accepted = true;
      test = behindRouter { a.vivarium.uplink.link.delay = "50ms"; };
    };
    "a delay with a space" = {
      accepted = false;
      test = behindRouter { a.vivarium.uplink.link.delay = "50 ms"; };
    };
    "jitter with a delay" = {
      accepted = true;
      test = behindRouter {
        a.vivarium.uplink.link = {
          delay = "50ms";
          jitter = "5ms";
        };
      };
    };
    "jitter on receive, with the delay for both" = {
      accepted = true;
      test = behindRouter {
        a.vivarium.uplink.link = {
          delay = "50ms";
          receive.jitter = "5ms";
        };
      };
    };
    "jitter on send, with a delay on receive only" = {
      accepted = false;
      test = behindRouter {
        a.vivarium.uplink.link = {
          receive.delay = "50ms";
          send.jitter = "5ms";
        };
      };
    };
    "jitter without a delay" = {
      accepted = false;
      test = behindRouter { a.vivarium.uplink.link.jitter = "5ms"; };
    };
    "a dinix guest's uplink, which the router shapes" = {
      accepted = true;
      test = behindRouter { box = dinix { vivarium.uplink.link.delay = "50ms"; }; };
    };
    "a dinix guest's own vec1" = {
      accepted = false;
      test = behindRouter { box = dinix { vivarium.lan.link.delay = "50ms"; }; };
    };
    "a template without a link" = {
      accepted = true;
      test = behindRouter { base = { }; } // {
        templates.worker = { };
      };
    };
    "a template's uplink" = {
      accepted = false;
      test = behindRouter { base = { }; } // {
        templates.worker.vivarium.uplink.link.delay = "50ms";
      };
    };
  };

  wrong = lib.filterAttrs (_: case: evaluates "link-refusal" case.test != case.accepted) cases;
in
pkgs.runCommand "link-refusals" { } ''
  ${lib.concatMapStringsSep "\n" (name: ''
    echo "link-refusals: ${name}: ${
      if cases.${name}.accepted then "refused, but it is valid" else "accepted, but it is not valid"
    }" >&2
  '') (lib.attrNames wrong)}
  ${if wrong == { } then "touch $out" else "exit 1"}
''
