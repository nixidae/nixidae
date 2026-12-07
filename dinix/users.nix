/**
  dinix's user database: {option}`users.users` and {option}`users.groups`
  over the shared root init module (`rootinit.nix`), which holds the accounts
  and renders passwd, group, shadow and nsswitch.conf for dinix and for
  nixkube alike.

  A field left null keeps the module's value: root and nobody have theirs at
  `mkDefault`, so `users.users.root.shell` alone changes only the shell.
*/
{
  config,
  pkgs,
  lib,
  ...
}:
let
  inherit (lib) mkOption types;
  nullable =
    type: description:
    mkOption {
      type = types.nullOr type;
      default = null;
      inherit description;
    };

  usertype = types.submodule (
    { name, ... }:
    {
      options = {
        name = mkOption {
          type = types.str;
          default = name;
        };
        uid = nullable types.int "Numeric user id.";
        gid = nullable types.int "Numeric primary group id.";
        comment = nullable types.str "The GECOS field.";
        homeDir = nullable types.str "The home directory; `/home/<name>` when null and the module has none.";
        shell = mkOption {
          type = types.nullOr (types.either types.path types.package);
          default = null;
          apply = x: if lib.isDerivation x then lib.getExe x else x;
          description = "The login shell; `/bin/sh` when null and the module has none.";
        };
      };
    }
  );

  grouptype = types.submodule (
    { name, ... }:
    {
      options = {
        name = mkOption {
          type = types.str;
          default = name;
        };
        gid = nullable types.int "Numeric group id.";
        users = mkOption {
          type = types.listOf types.str;
          default = [ ];
          description = "Members beside the accounts whose primary group this is.";
        };
      };
    }
  );

  given = lib.filterAttrs (_: v: v != null);
in
{
  options.users = {
    enable = lib.mkEnableOption "a user database for this configuration";
    users = mkOption {
      type = types.attrsOf usertype;
      default = { };
      description = "Accounts to put in passwd, one attribute per account. See {option}`rootInit.users`.";
    };
    groups = mkOption {
      type = types.attrsOf grouptype;
      default = { };
      description = "Groups to put in group, one attribute per group. See {option}`rootInit.groups`.";
    };
    installAtRuntime = mkOption {
      type = types.bool;
      default = false;
      description = ''
        How the user database reaches the container: by copying it into the
        root filesystem at startup, rather than by mounting it.

        Those are the two deliveries, and this picks between them. It is off by
        default because a container root filesystem is usually read-only, and
        because a volume mounted over /etc hides the /etc/hosts and
        /etc/resolv.conf the runtime puts there, which takes out name
        resolution. The other delivery is to mount the files in
        {option}`users.files` one at a time, which is what a read-only or
        non-root container has to do.

        Setting this without {option}`users.enable` is an error rather than a
        silent no-op.

        Turning this on puts a shell, rsync and coreutils in the closure of
        {option}`containerWrapper`, which is otherwise a plain binary
        wrapper.
      '';
    };
    files = mkOption {
      type = types.package;
      readOnly = true;
      description = ''
        The store path holding the user database, as `etc/passwd`, `etc/group`,
        `etc/shadow` and `etc/nsswitch.conf`.

        This is {option}`configDir`, which carries the rest of the generated
        configuration as well. Mount the one file you want out of it, a file at
        a time: a whole-directory mount over /etc hides what the runtime puts
        there.

        A process that calls `getpwuid` on its own uid fails outright when the
        uid is absent from passwd, so the content matters even where nothing
        reads the file directly.

        Every account in `etc/shadow` is locked, and the file is world-readable
        because everything in the Nix store is. That is safe only because it
        holds no hashes. Do not replace it with one that does; mount the real
        file instead.
      '';
    };
  };

  config = {
    rootInit.users = lib.mapAttrs' (
      _: u:
      lib.nameValuePair u.name (given {
        inherit (u)
          uid
          gid
          comment
          shell
          ;
        home = u.homeDir;
      })
    ) config.users.users;
    rootInit.groups = lib.mapAttrs' (
      _: g:
      lib.nameValuePair g.name (
        given { inherit (g) gid; }
        // {
          members = g.users;
        }
      )
    ) config.users.groups;

    users.files = config.configDir;

    internal.etcFiles = lib.mapAttrs' (name: lib.nameValuePair "etc/${name}") config.rootInit.etc;

    internal.usersInstallScript = lib.mkIf config.users.installAtRuntime (
      lib.throwIf (!config.users.enable)
        "users.installAtRuntime is set but users.enable is not, so there is no user database to install."
        (
          pkgs.writeScriptBin "usergroupinstall" # bash
            ''
              #! ${pkgs.runtimeShell}
              export PATH=${
                lib.makeBinPath [
                  pkgs.rsync
                  pkgs.coreutils
                ]
              }:$PATH

              rsync --archive ${config.users.files}/ /
              ${lib.concatLines (
                lib.mapAttrsToList (name: user: ''
                  mkdir --parents ${user.home}
                  chown -R ${name} ${user.home}
                '') (lib.filterAttrs (_: u: u.createHome) config.rootInit.users)
              )}
            ''
        )
    );
  };
}
