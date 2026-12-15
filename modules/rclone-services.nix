{
  lib,
  pkgs,
  cfg,
  serviceCfg,
  userService,
}:

let
  inherit (import ./rclone-common.nix { inherit lib; }) settingsType settingsEnvironment;

  serveProtocolNotifies = [
    "dlna"
    "http"
    "restic"
    "webdav"
  ];

  globalEnvironment = settingsEnvironment cfg.settings // cfg.environment;

  instanceEnvironment =
    instance: globalEnvironment // settingsEnvironment instance.settings // instance.environment;

  commonInstanceOptions = {
    settings = lib.mkOption {
      type = settingsType;
      default = { };
      description = "Per-instance rclone settings overriding programs.rclone.settings.";
    };

    environment = lib.mkOption {
      type = lib.types.attrsOf lib.types.str;
      default = { };
      description =
        if userService then
          "Additional environment variables for this rclone user service."
        else
          "Additional environment variables for this rclone instance.";
    };

    environmentFile = lib.mkOption {
      type = lib.types.nullOr lib.types.str;
      default = null;
      description =
        if userService then
          "Optional systemd EnvironmentFile for runtime secrets."
        else
          "Optional EnvironmentFile for secrets or instance-specific rclone variables.";
    };

    extraArgs = lib.mkOption {
      type = lib.types.listOf lib.types.str;
      default = [ ];
      description = "Extra command-line arguments appended to the rclone command.";
    };
  }
  // lib.optionalAttrs (!userService) {
    user = lib.mkOption {
      type = lib.types.str;
      default = "root";
      description = "User account used to run the rclone service.";
    };

    group = lib.mkOption {
      type = lib.types.str;
      default = "root";
      description = "Group used to run the rclone service.";
    };
  };

  mountType = lib.types.submodule (
    { name, ... }: {
      options = commonInstanceOptions // {
        enable = lib.mkEnableOption "rclone mount ${name}";

        remote = lib.mkOption {
          type = lib.types.str;
          example = "media:";
          description = "rclone remote:path to mount.";
        };

        mountPoint = lib.mkOption {
          type = lib.types.str;
          example = if userService then "%h/mnt/media" else "/mnt/media";
          description = if userService then "User mount point." else "Local mount point.";
        };
      };
    }
  );

  serveType = lib.types.submodule (
    { name, ... }: {
      options = commonInstanceOptions // {
        enable = lib.mkEnableOption "rclone serve instance ${name}";

        protocol = lib.mkOption {
          type = lib.types.enum [
            "dlna"
            "docker"
            "ftp"
            "http"
            "nfs"
            "restic"
            "s3"
            "sftp"
            "webdav"
          ];
          description = "Protocol passed to rclone serve.";
        };

        remote = lib.mkOption {
          type = lib.types.str;
          example = "media:";
          description = "rclone remote:path to serve.";
        };
      };
    }
  );

  rcdType = lib.types.submodule (
    { name, ... }: {
      options = commonInstanceOptions // {
        enable = lib.mkEnableOption "rclone rcd instance ${name}";
      };
    }
  );

  jobType = lib.types.submodule (
    { name, ... }: {
      options = commonInstanceOptions // {
        enable = lib.mkEnableOption "rclone job ${name}";

        command = lib.mkOption {
          type = lib.types.str;
          example = "sync";
          description = "rclone subcommand to run.";
        };

        arguments = lib.mkOption {
          type = lib.types.listOf lib.types.str;
          default = [ ];
          example =
            if userService then
              [
                "%h/Documents"
                "backup:documents"
              ]
            else
              [
                "/srv/data"
                "backup:data"
              ];
          description = "Positional arguments passed after the rclone subcommand.";
        };

        onCalendar = lib.mkOption {
          type = lib.types.nullOr lib.types.str;
          default = null;
          example = "daily";
          description =
            if userService then
              "Optional systemd OnCalendar schedule."
            else
              "Optional systemd OnCalendar schedule. Null creates only the service.";
        };

        persistent = lib.mkOption {
          type = lib.types.bool;
          default = true;
          description = "Whether a scheduled timer catches up after downtime.";
        };
      };
    }
  );

  effectiveCacheDir =
    instance:
    lib.findFirst (v: v != null) null [
      (instance.environment.RCLONE_CACHE_DIR or null)
      instance.settings."cache-dir"
      (cfg.environment.RCLONE_CACHE_DIR or null)
      cfg.settings."cache-dir"
    ];

  cacheMountsFor =
    instance:
    let
      dir = effectiveCacheDir instance;
    in
    lib.optional (dir != null && (lib.hasPrefix "/" dir || lib.hasPrefix "%" dir)) dir;

  enabledMounts = lib.filterAttrs (_: value: value.enable) serviceCfg.mounts;
  enabledServe = lib.filterAttrs (_: value: value.enable) serviceCfg.serve;
  enabledRcd = lib.filterAttrs (_: value: value.enable) serviceCfg.rcd;
  enabledJobs = lib.filterAttrs (_: value: value.enable) serviceCfg.jobs;

  mountUsesAllowOther =
    instance:
    (cfg.settings."allow-other" or null) == true
    || (instance.settings."allow-other" or null) == true
    || lib.any (arg: arg == "--allow-other" || lib.hasPrefix "--allow-other=" arg) instance.extraArgs;

  fuseAllowOtherRequired = lib.any mountUsesAllowOther (builtins.attrValues enabledMounts);

  quoteArgs = args: lib.concatMapStringsSep " " lib.escapeShellArg args;

  environmentFiles =
    instance: lib.optional (instance.environmentFile != null) instance.environmentFile;

  mountEnvironment =
    instance:
    {
      PATH =
        (
          if userService then
            "/run/wrappers/bin:/run/current-system/sw/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:"
          else
            "/run/wrappers/bin:"
        )
        + lib.makeBinPath [
          pkgs.fuse3
          pkgs.coreutils
        ];
    }
    // instanceEnvironment instance;

  # The service model is shared; only the systemd module representation differs.
  renderService =
    instance:
    {
      description,
      type,
      command,
      mount ? false,
      cache ? false,
      daemon ? true,
    }:
    let
      environment = if mount then mountEnvironment instance else instanceEnvironment instance;
      service = {
        Type = type;
        EnvironmentFile = environmentFiles instance;
        ExecStart = command;
      }
      // lib.optionalAttrs daemon {
        SuccessExitStatus = "143";
        Restart = "on-failure";
        RestartSec = if userService then 5 else "5s";
      }
      // lib.optionalAttrs mount {
        ExecStartPre =
          if userService then
            "${pkgs.coreutils}/bin/mkdir -p -- ${lib.escapeShellArg instance.mountPoint}"
          else
            "+${pkgs.coreutils}/bin/install -d -o ${lib.escapeShellArg instance.user} -g ${lib.escapeShellArg instance.group} -- ${lib.escapeShellArg instance.mountPoint}";
      };
      network = [ "network-online.target" ];
    in
    if userService then
      {
        Unit = {
          Description = description;
          After = network;
          Wants = network;
        }
        // lib.optionalAttrs cache { RequiresMountsFor = cacheMountsFor instance; };
        Service = service // {
          Environment = lib.mapAttrsToList (name: value: "${name}=${value}") environment;
        };
      }
      // lib.optionalAttrs daemon { Install.WantedBy = [ "default.target" ]; }
    else
      {
        inherit description environment;
        wants = network;
        after = network;
        serviceConfig = service // {
          User = instance.user;
          Group = instance.group;
        };
      }
      // lib.optionalAttrs cache { unitConfig.RequiresMountsFor = cacheMountsFor instance; }
      // lib.optionalAttrs daemon { wantedBy = [ "multi-user.target" ]; };

  mkServices =
    kind: instances: describe:
    lib.mapAttrs' (
      name: instance:
      lib.nameValuePair "rclone-${kind}-${name}" (renderService instance (describe name instance))
    ) instances;

  mountServices = mkServices "mount" enabledMounts (
    name: instance: {
      description = "rclone mount ${name}";
      type = "notify";
      command = "${cfg.package}/bin/rclone mount ${lib.escapeShellArg instance.remote} ${lib.escapeShellArg instance.mountPoint} ${quoteArgs instance.extraArgs}";
      mount = true;
      cache = true;
    }
  );

  serveServices = mkServices "serve" enabledServe (
    name: instance: {
      description = "rclone serve ${instance.protocol} (${name})";
      type = if lib.elem instance.protocol serveProtocolNotifies then "notify" else "simple";
      command = "${cfg.package}/bin/rclone serve ${lib.escapeShellArg instance.protocol} ${lib.escapeShellArg instance.remote} ${quoteArgs instance.extraArgs}";
      cache = true;
    }
  );

  rcdServices = mkServices "rcd" enabledRcd (
    name: instance: {
      description = "rclone remote control daemon (${name})";
      type = "simple";
      command = "${cfg.package}/bin/rclone rcd ${quoteArgs instance.extraArgs}";
    }
  );

  jobServices = mkServices "job" enabledJobs (
    name: instance: {
      description = "rclone job ${name}";
      type = "oneshot";
      command = "${cfg.package}/bin/rclone ${lib.escapeShellArg instance.command} ${
        quoteArgs (instance.arguments ++ instance.extraArgs)
      }";
      daemon = false;
    }
  );

  jobTimers = lib.mapAttrs' (
    name: instance:
    let
      timer = {
        OnCalendar = instance.onCalendar;
        Persistent = instance.persistent;
        Unit = "rclone-job-${name}.service";
      };
    in
    lib.nameValuePair "rclone-job-${name}" (
      if userService then
        {
          Unit.Description = "Schedule rclone job ${name}";
          Timer = timer;
          Install.WantedBy = [ "timers.target" ];
        }
      else
        {
          wantedBy = [ "timers.target" ];
          timerConfig = timer;
        }
    )
  ) (lib.filterAttrs (_: value: value.onCalendar != null) enabledJobs);

  noInstances =
    enabledMounts == { } && enabledServe == { } && enabledRcd == { } && enabledJobs == { };
  assertions = [
    {
      assertion = noInstances || cfg.enable;
      message = "services.rclone requires programs.rclone.enable = true";
    }
  ]
  ++ lib.optional userService {
    assertion = pkgs.stdenv.hostPlatform.isLinux || noInstances;
    message = "services.rclone in this module currently supports Linux/systemd user services only";
  }
  ++ [
    {
      assertion = lib.all (name: builtins.match "^[A-Za-z0-9_.-]+$" name != null) (
        builtins.attrNames enabledMounts
        ++ builtins.attrNames enabledServe
        ++ builtins.attrNames enabledRcd
        ++ builtins.attrNames enabledJobs
      );
      message = "services.rclone instance names may contain only letters, digits, '_', '-' and '.'";
    }
  ];
in
{
  inherit
    mountType
    serveType
    rcdType
    jobType
    globalEnvironment
    fuseAllowOtherRequired
    assertions
    ;
  services = mountServices // serveServices // rcdServices // jobServices;
  timers = jobTimers;
}
