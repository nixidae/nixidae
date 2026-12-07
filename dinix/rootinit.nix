# SPDX-License-Identifier: Apache-2.0

/**
  Root init: what a container from a scratch image wants in its root
  filesystem, as steps for dinix-init and for nixkube's NRI (RFC-009
  Proposal 7). The same steps render two ways:

  - {option}`rootInit.init`: the shape a nixkube StorePaths resource holds in
    `spec.init.<system>`.
  - {option}`rootInit.specText`: dinix-init's spec (`dinix-init/src/spec.rs`).

  The steps run in a fixed order: every mustExist, the dirs with parents
  first, the copies, then the links. Ids are numeric and the container's own.

  Accounts root and nobody and their groups are always there, at
  `mkDefault`. The defaults ({option}`rootInit.defaults`) copy in passwd,
  group, a locked shadow, nsswitch.conf, services and protocols, and a CA
  bundle, and make /tmp, /var/tmp and a home for each account. dinix turns
  them off: it mounts {option}`rootInit.etc`'s files instead.
*/
{
  config,
  lib,
  pkgs,
  ...
}:
let
  cfg = config.rootInit;
  inherit (lib) mkOption types;

  # The runtime writes these after NRI and dinix-init run, or mounts them; a
  # step here would fight it.
  runtimeFiles = [
    "/etc/hosts"
    "/etc/hostname"
    "/etc/resolv.conf"
  ];

  id = types.ints.between 0 4294967294;
  mode = types.strMatching "[0-7]{3,4}";

  user = types.submodule (
    { name, config, ... }:
    {
      options = {
        uid = mkOption { type = id; };
        gid = mkOption { type = id; };
        comment = mkOption {
          type = types.str;
          default = "";
        };
        home = mkOption {
          type = types.str;
          default = "/home/${name}";
        };
        createHome = mkOption {
          type = types.bool;
          default = config.home != "/var/empty";
          description = "Whether to make the home, mode 0700, owned by the account.";
        };
        shell = mkOption {
          type = types.str;
          default = "/bin/sh";
        };
      };
    }
  );

  group = types.submodule {
    options = {
      gid = mkOption { type = id; };
      members = mkOption {
        type = types.listOf types.str;
        default = [ ];
      };
    };
  };

  depth = path: lib.length (lib.splitString "/" path);
  sortedDirs = lib.sort (
    a: b: if depth a.name == depth b.name then a.name < b.name else depth a.name < depth b.name
  ) (lib.mapAttrsToList lib.nameValuePair cfg.dirs);

  idField = value: if value == null then "-" else toString value;

  byId = key: lib.sort (a: b: a.value.${key} < b.value.${key});
  users = byId "uid" (lib.mapAttrsToList lib.nameValuePair cfg.users);
  groups = byId "gid" (lib.mapAttrsToList lib.nameValuePair cfg.groups);

  etc = {
    passwd = lib.concatLines (
      map (
        u:
        "${u.name}:x:${toString u.value.uid}:${toString u.value.gid}:${u.value.comment}:${u.value.home}:${u.value.shell}"
      ) users
    );
    group = lib.concatLines (
      map (g: "${g.name}:x:${toString g.value.gid}:${lib.concatStringsSep "," g.value.members}") groups
    );
    # `*` refuses every password. `!` does too, but OpenSSH on Linux reads a
    # leading `!` as a locked account and, with PAM off, refuses key logins as
    # well (OpenSSH 10.5p1, platform.c). No hash ever goes here: the store is
    # world-readable.
    shadow = lib.concatLines (map (u: "${u.name}:*:1::::::") users);
    # A database left out has no source in glibc: sshd then calls a real
    # account an "invalid user".
    "nsswitch.conf" = lib.concatLines [
      "passwd:    files"
      "group:     files"
      "shadow:    files"
      "hosts:     files dns"
      "services:  files"
      "protocols: files"
    ];
  };

  # Files, not links to each writeText: a copy step reads its source with no
  # symlink followed.
  files = pkgs.runCommandLocal "root-init-etc" { } (
    lib.concatLines (
      lib.mapAttrsToList (
        name: text: "install -D --mode 0444 ${pkgs.writeText "root-init-${name}" text} $out/etc/${name}"
      ) etc
    )
  );

  checked =
    let
      named = lib.attrNames cfg.copies ++ lib.attrNames cfg.links;
      refused = lib.filter (path: lib.elem path runtimeFiles) named;
    in
    lib.throwIf (refused != [ ])
      "rootInit: ${lib.concatStringsSep ", " refused} belongs to the container runtime, which writes or mounts it"
      true;
in
{
  options.rootInit = {
    defaults = mkOption {
      type = types.bool;
      default = true;
      description = "Whether to add the accounts, /etc files, temporary directories, homes and CA bundle above.";
    };

    caCertificates = mkOption {
      type = types.nullOr types.package;
      default = if cfg.defaults then pkgs.cacert else null;
      defaultText = lib.literalExpression "pkgs.cacert, with the defaults";
      description = "The CA bundle's package, copied to /etc/ssl/certs/ca-certificates.crt; null for none.";
    };

    users = mkOption {
      type = types.attrsOf user;
      default = { };
      description = "Accounts in the copied /etc/passwd and /etc/shadow.";
    };

    groups = mkOption {
      type = types.attrsOf group;
      default = { };
      description = "Groups in the copied /etc/group.";
    };

    mustExist = mkOption {
      type = types.attrsOf (
        types.submodule {
          options.kind = mkOption {
            type = types.enum [
              "any"
              "dir"
              "file"
            ];
            default = "dir";
          };
        }
      );
      default = { };
      description = "Paths that must already be there, keyed by path, such as where a volume mounts.";
    };

    dirs = mkOption {
      type = types.attrsOf (
        types.submodule {
          options = {
            mode = mkOption {
              type = mode;
              default = "0755";
            };
            uid = mkOption {
              type = types.nullOr id;
              default = null;
              description = "Owner; null leaves an existing directory's owner, and a new one gets root.";
            };
            gid = mkOption {
              type = types.nullOr id;
              default = null;
            };
          };
        }
      );
      default = { };
      description = "Directories to make, keyed by path. Parents are made first.";
    };

    copies = mkOption {
      type = types.attrsOf (
        types.submodule {
          options = {
            source = mkOption {
              type = types.str;
              description = "A file in the store.";
            };
            mode = mkOption {
              type = mode;
              default = "0644";
            };
            uid = mkOption {
              type = id;
              default = 0;
            };
            gid = mkOption {
              type = id;
              default = 0;
            };
          };
        }
      );
      default = { };
      description = "Files to copy in, keyed by path. A copy replaces what is there.";
    };

    links = mkOption {
      type = types.attrsOf types.str;
      default = { };
      description = "Symlinks, keyed by path, to their target. One already there must have the same target.";
    };

    etc = mkOption {
      type = types.attrsOf types.str;
      readOnly = true;
      description = "The text of passwd, group, shadow and nsswitch.conf, keyed by file name.";
    };

    files = mkOption {
      type = types.package;
      readOnly = true;
      description = "The store path that holds {option}`rootInit.etc` as etc/passwd, group, shadow and nsswitch.conf.";
    };

    init = mkOption {
      type = types.attrs;
      readOnly = true;
      description = "The steps as a StorePaths resource holds them in `spec.init.<system>`.";
    };

    specText = mkOption {
      type = types.str;
      readOnly = true;
      description = "The steps as dinix-init's spec.";
    };
  };

  config.rootInit = lib.mkMerge [
    {
      users = lib.mapAttrsRecursive (_: lib.mkDefault) {
        root = {
          uid = 0;
          gid = 0;
          comment = "System administrator";
          home = "/root";
        };
        nobody = {
          uid = 65534;
          gid = 65534;
          comment = "Unprivileged account";
          home = "/var/empty";
          shell = "/sbin/nologin";
        };
      };
      # nginx asks for `nogroup`, a Debian-built program for `nobody`.
      groups = lib.mapAttrsRecursive (_: lib.mkDefault) {
        root.gid = 0;
        nobody.gid = 65534;
        nogroup.gid = 65534;
      };
    }
    (lib.mkIf cfg.defaults {
      copies = {
        "/etc/passwd".source = "${files}/etc/passwd";
        "/etc/group".source = "${files}/etc/group";
        "/etc/shadow" = {
          source = "${files}/etc/shadow";
          mode = "0600";
        };
        "/etc/nsswitch.conf".source = "${files}/etc/nsswitch.conf";
        "/etc/services".source = "${pkgs.iana-etc}/etc/services";
        "/etc/protocols".source = "${pkgs.iana-etc}/etc/protocols";
      };
      dirs = {
        "/tmp".mode = "1777";
        "/var/tmp".mode = "1777";
      }
      // lib.mapAttrs' (
        _: u:
        lib.nameValuePair u.home {
          mode = "0700";
          inherit (u) uid gid;
        }
      ) (lib.filterAttrs (_: u: u.createHome) cfg.users);
    })
    (lib.mkIf (cfg.caCertificates != null) {
      copies."/etc/ssl/certs/ca-certificates.crt".source =
        "${cfg.caCertificates}/etc/ssl/certs/ca-bundle.crt";
    })
    {
      inherit etc files;

      init =
        assert checked;
        lib.filterAttrs (_: v: v != { }) {
          inherit (cfg) links;
          mustExist = lib.mapAttrs (_: m: { inherit (m) kind; }) cfg.mustExist;
          dirs = lib.mapAttrs (_: d: lib.filterAttrs (_: v: v != null) d) cfg.dirs;
          copies = cfg.copies;
        };

      specText =
        assert checked;
        lib.concatLines (
          [ "# Generated by dinix rootInit. See dinix-init/src/spec.rs." ]
          ++ lib.mapAttrsToList (path: m: "must-exist\t${path}\t${m.kind}") cfg.mustExist
          ++ map (
            d: "dir\t${d.name}\t${d.value.mode}\t${idField d.value.uid}\t${idField d.value.gid}"
          ) sortedDirs
          ++ lib.mapAttrsToList (
            path: c: "copy\t${path}\t${c.source}\t${c.mode}\t${toString c.uid}\t${toString c.gid}"
          ) cfg.copies
          ++ lib.mapAttrsToList (path: target: "link\t${path}\t${target}") cfg.links
        );
    }
  ];
}
