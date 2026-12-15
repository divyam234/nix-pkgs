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
    userService = false;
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
      enable = lib.mkEnableOption "rclone";

      package = lib.mkOption {
        type = lib.types.package;
        default = pkgs.rclone;
        defaultText = lib.literalExpression "pkgs.rclone";
        description = "rclone package to install and use for generated services.";
      };

      settings = lib.mkOption {
        type = settingsType;
        default = { };
        description = ''
          Typed rclone settings generated from the packaged rclone binary.
          Values are exported as RCLONE_* environment variables, so explicit
          command-line flags can still override them per invocation.
        '';
      };

      environment = lib.mkOption {
        type = lib.types.attrsOf lib.types.str;
        default = { };
        example = {
          RCLONE_CONFIG_MEDIA_TYPE = "drive";
        };
        description = ''
          Additional global rclone environment variables, including
          RCLONE_CONFIG_<REMOTE>_* remote configuration.
        '';
      };

      schema = lib.mkOption {
        type = lib.types.attrs;
        readOnly = true;
        default = schema;
        description = "Complete generated rclone schema, including flags and backend providers.";
      };
    };

    services.rclone = {
      mounts = lib.mkOption {
        type = lib.types.attrsOf mountType;
        default = { };
        description = "Declarative rclone mount services.";
      };

      serve = lib.mkOption {
        type = lib.types.attrsOf serveType;
        default = { };
        description = "Declarative rclone serve services.";
      };

      rcd = lib.mkOption {
        type = lib.types.attrsOf rcdType;
        default = { };
        description = "Declarative rclone remote-control daemon services.";
      };

      jobs = lib.mkOption {
        type = lib.types.attrsOf jobType;
        default = { };
        description = "Declarative one-shot or scheduled rclone commands.";
      };
    };
  };

  config = lib.mkMerge [
    (lib.mkIf cfg.enable {
      environment.systemPackages = [ cfg.package ];
      environment.variables = globalEnvironment;
      programs.fuse.userAllowOther = lib.mkIf fuseAllowOtherRequired true;
    })

    {
      inherit (shared) assertions;

      systemd.services = shared.services;
      systemd.timers = shared.timers;
    }
  ];
}
