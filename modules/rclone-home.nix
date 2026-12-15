{
  lib,
  pkgs,
  config,
  ...
}:

let
  inherit (import ./rclone-common.nix { inherit lib; }) schema settingsType;
  cfg = config.programs.rclone;
  shared = import ./rclone-services.nix {
    inherit lib pkgs cfg;
    serviceCfg = config.services.rclone;
    userService = true;
  };
  inherit (shared)
    mountType
    serveType
    rcdType
    jobType
    globalEnvironment
    fuseAllowOtherRequired
    ;
in
{

  options = {
    programs.rclone = {

      settings = lib.mkOption {
        type = settingsType;
        default = { };
        description = "Typed rclone settings exported as RCLONE_* session variables.";
      };

      environment = lib.mkOption {
        type = lib.types.attrsOf lib.types.str;
        default = { };
        example.RCLONE_CONFIG_MEDIA_TYPE = "drive";
        description = "Additional global rclone environment variables.";
      };

      schema = lib.mkOption {
        type = lib.types.attrs;
        readOnly = true;
        default = schema;
        description = "Complete generated rclone schema.";
      };
    };

    services.rclone = {
      mounts = lib.mkOption {
        type = lib.types.attrsOf mountType;
        default = { };
        description = "Declarative user rclone mount services.";
      };

      serve = lib.mkOption {
        type = lib.types.attrsOf serveType;
        default = { };
        description = "Declarative user rclone serve services.";
      };

      rcd = lib.mkOption {
        type = lib.types.attrsOf rcdType;
        default = { };
        description = "Declarative user rclone RC daemon services.";
      };

      jobs = lib.mkOption {
        type = lib.types.attrsOf jobType;
        default = { };
        description = "Declarative one-shot or scheduled user rclone jobs.";
      };
    };
  };

  config = lib.mkMerge [
    (lib.mkIf cfg.enable {
      home.sessionVariables = globalEnvironment;
      warnings = lib.optional fuseAllowOtherRequired ''
        rclone mount uses --allow-other. Home Manager cannot modify /etc/fuse.conf;
        enable user_allow_other on the host (on NixOS: programs.fuse.userAllowOther = true).
      '';
    })

    {
      inherit (shared) assertions;

      systemd.user.services = shared.services;
      systemd.user.timers = shared.timers;
    }
  ];
}
