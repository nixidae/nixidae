# The project tables of the root README and of the organisation's profile,
# from nix/projects.nix. Each README has its table between two comments,
# `projects:start` and `projects:end`. nix/shared-config.nix writes and checks
# them. nixidae/nixidae#1988.
{ lib, pkgs }:
let
  inherit (import ./projects.nix) groups;
  # A project with a `source` is a part of another one.
  sources = lib.concatMap (group: lib.filter (project: !project ? source) group.projects) groups;

  # A source that nobody lists is one that no reader finds.
  unlisted = lib.subtractLists (map (project: project.name) sources ++ [ "dotgithub" ]) (
    lib.attrNames (import ./members.nix)
  );

  start = "<!-- projects:start: from nix/projects.nix, by `nix run --file . shared-config-update` -->\n";
  end = "<!-- projects:end -->";

  withTable =
    file: table:
    let
      text = lib.splitString start (lib.readFile file);
      tail = lib.splitString end (lib.last text);
    in
    if unlisted != [ ] then
      throw "nix/projects.nix does not list ${lib.concatStringsSep ", " unlisted}"
    else if lib.length text != 2 || lib.length tail != 2 then
      throw "${toString file} does not have one projects:start and one projects:end"
    else
      pkgs.writeText "README.md" "${lib.head text}${start}\n${table}\n${end}${lib.last tail}";

  profileGroup = group: ''
    ### ${group.title}

    ${group.intro}

    | Project | What it is | Code |
    | --- | --- | --- |
    ${lib.concatMapStringsSep "\n" (
      project:
      "| [**${project.name}**](https://nixidae.org/${project.name}/) | ${project.tagline} ${project.blurb} | [${project.name}](https://github.com/nixidae/${project.source or project.name}) |"
    ) group.projects}
  '';
in
[
  {
    path = "README.md";
    original = withTable ../README.md ''
      | directory | what it is |
      | --- | --- |
      ${lib.concatMapStringsSep "\n" (
        project: "| [`${project.name}`](https://nixidae.org/${project.name}/) | ${project.tagline} |"
      ) sources}
      | `dotgithub` | `nixidae/.github`: the organisation profile and community files. |
    '';
  }
  {
    path = "dotgithub/profile/README.md";
    original = withTable ../dotgithub/profile/README.md (
      lib.concatMapStringsSep "\n" profileGroup groups
    );
  }
]
