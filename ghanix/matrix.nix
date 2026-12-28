# A matrix computed when the workflow runs, not when it is rendered.
#
# A rendered matrix names its cases, so it goes stale when what defines them
# moves: a nixpkgs bump that packages a new Nix minor adds a lane, and the
# committed workflow does not know it (nixidae/nixidae#1871). Here a first job
# evaluates the cases from the checkout and writes them as one JSON output;
# every other job reads its group with `fromJson`.
#
# The dispatch input `select` narrows a run to some groups or cases. It
# reaches Nix through the environment, never through Nix or shell text.
{ lib }:
let
  splitSelection =
    select: lib.filter (t: t != "") (lib.splitString "," (lib.replaceStrings [ " " ] [ "," ] select));
in
rec {
  /**
    The cases of `groups` that `select` names.

    # Inputs

    `groups`
    : Attrset of group name to list of case names

    `select`
    : Comma- or space-separated names. A group name takes the whole group, a
      case name takes that case from every group that has it. Empty takes
      everything. An unknown name throws.

    # Type

    ```
    selectCases :: { ${group} :: [String] } -> String -> { ${group} :: [String] }
    ```
  */
  selectCases =
    groups: select:
    let
      tokens = splitSelection select;
      cases = lib.unique (lib.concatLists (lib.attrValues groups));
      unknown = lib.filter (t: !(groups ? ${t}) && !(lib.elem t cases)) tokens;
    in
    if tokens == [ ] then
      groups
    else if unknown != [ ] then
      throw "select names no group and no case: ${lib.concatStringsSep ", " unknown}. Groups: ${lib.concatStringsSep ", " (lib.attrNames groups)}. Cases: ${lib.concatStringsSep ", " cases}."
    else
      lib.mapAttrs (
        group: names: if lib.elem group tokens then names else lib.filter (c: lib.elem c tokens) names
      ) groups;

  /**
    A `run-name` that marks a run narrowed by a dispatch input:
    `<workflow> [select: <value>]`. A full run has the workflow's name.

    # Inputs

    `input`
    : Name of the `workflow_dispatch` input that names a part of the workflow

    # Type

    ```
    narrowedRunName :: String -> String
    ```
  */
  narrowedRunName =
    input:
    "\${{ inputs.${input} != '' && format('{0} [select: {1}]', github.workflow, inputs.${input}) || github.workflow }}";

  /**
    A job that evaluates a workflow's cases, and what the other jobs need to
    read them.

    # Inputs

    `cases`
    : Attribute path, from the job's working directory, to a function of the
      selection string (`selectCases groups` fits)

    `setup`
    : Steps that check out the tree and install Nix

    `ghanix`
    : ghanix options for the job, such as `nix.install` in place of a setup
      step (default `{ }`)

    `job`
    : Name of the job (default `cases`)

    `runsOn`
    : Runner label (default `ubuntu-24.04`)

    # Output

    `jobs`
    : `{ ${job} = <the job>; }`, to merge into the workflow's jobs

    `inputs`
    : The `workflow_dispatch.inputs` declaring `select`

    `runName`
    : A `run-name` that marks a narrowed run, so a reader (and `pins land`)
      tells it from a full one: `<workflow> [select: <selection>]`

    `matrix group`
    : The expression a job's `strategy.matrix` axis takes

    `forGroup group job`
    : `job` with `needs` on the cases job and an `if` that skips it when its
      group is empty, joined with `&&` to the job's own `if`. GitHub fails a
      job whose matrix is an empty list, so every job that reads a group
      needs this. A job with no matrix takes it too, to run only when
      `select` names its group.
  */
  dynamicMatrix =
    {
      cases,
      setup,
      ghanix ? { },
      job ? "cases",
      runsOn ? "ubuntu-24.04",
    }:
    let
      # GitHub's expression strings take single quotes only.
      groupExpr = group: "fromJson(needs.${job}.outputs.cases)['${group}']";
    in
    {
      jobs.${job} = {
        runs-on = runsOn;
        timeout-minutes = 20;
        # It evaluates and builds nothing, so it needs no room.
        ghanix = lib.mkMerge [
          { freeDiskSpace.enable = false; }
          ghanix
        ];
        outputs.cases = "\${{ steps.cases.outputs.cases }}";
        steps = setup ++ [
          {
            id = "cases";
            name = "Evaluate the cases";
            env.SELECT = "\${{ inputs.select }}";
            # An assignment carries the status of its substitution, so a
            # failed evaluation fails the step. `echo "cases=$(...)"` does not.
            run = ''cases=$(nix eval --json --impure --file . ${lib.escapeShellArg cases} --apply 'f: f (builtins.getEnv "SELECT")'); echo "cases=$cases" >> "$GITHUB_OUTPUT"'';
          }
        ];
      };

      inputs.select = {
        description = "Groups or cases to run, comma-separated; empty runs everything";
        required = false;
        type = "string";
        default = "";
      };

      runName = narrowedRunName "select";

      matrix = group: "\${{ ${groupExpr group} }}";

      forGroup =
        group: attrs:
        let
          nonEmpty = "join(${groupExpr group}, '') != ''";
        in
        attrs
        // {
          needs = lib.toList (attrs.needs or [ ]) ++ [ job ];
          # A job's own `if` must be a bare expression, not one in `${{ }}`.
          "if" = if attrs ? "if" then "(${attrs."if"}) && ${nonEmpty}" else nonEmpty;
        };
    };
}
