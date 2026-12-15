{
  description = "Personal Nix package flake for newer GitHub release packages";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    luciole = {
      url = "github:noctalia-dev/luciole/v1.2.0";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    umbriel = {
      url = "github:noctalia-dev/umbriel/v1.1.0";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    home-manager = {
      url = "github:nix-community/home-manager";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
      home-manager,
      luciole,
      umbriel,
    }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
      ];

      forAllSystems = nixpkgs.lib.genAttrs systems;
    in
    {
      overlays.default =
        final: prev:
        (import ./pkgs {
          pkgs = final;
          inherit prev;
        })
        // {
          luciole = final.callPackage "${luciole}/nix/package.nix" {
            buildRevision = luciole.shortRev or "v1.0.0";
          };
          umbriel = final.callPackage "${umbriel}/nix/package.nix" {
            rev = umbriel.shortRev or "unknown";
          };
        };

      homeManagerModules.default = {
        imports = [
          self.homeManagerModules.luciole
          self.homeManagerModules.umbriel
          self.homeManagerModules.rclone
        ];
        nixpkgs.overlays = [ self.overlays.default ];
      };
      homeManagerModules.luciole = { lib, pkgs, ... }: {
        imports = [ "${luciole}/nix/home-module.nix" ];
        programs.luciole.package = lib.mkDefault pkgs.luciole;
      };

      homeManagerModules.umbriel = { lib, pkgs, ... }: {
        imports = [ "${umbriel}/nix/home-module.nix" ];
        programs.umbriel.package = lib.mkDefault pkgs.umbriel;
      };

      nixosModules.umbriel = umbriel.nixosModules.default;

      nixosModules.rclone = { lib, pkgs, ... }: {
        imports = [ ./modules/rclone.nix ];
        programs.rclone.package = lib.mkDefault self.packages.${pkgs.stdenv.hostPlatform.system}.rclone;
      };

      homeManagerModules.rclone = { lib, pkgs, ... }: {
        imports = [ ./modules/rclone-home.nix ];
        programs.rclone.package = lib.mkDefault self.packages.${pkgs.stdenv.hostPlatform.system}.rclone;
      };

      lib.rclone = import ./lib/rclone-schema.nix { lib = nixpkgs.lib; };

      packages = forAllSystems (
        system:
        let
          config.allowUnfreePredicate = pkg: builtins.elem (nixpkgs.lib.getName pkg) [
            "sublimetext4"
            "sublimetext4-bin"
          ];
          prev = import nixpkgs { inherit system config; };
          pkgs = import nixpkgs {
            inherit system config;
            overlays = [ self.overlays.default ];
          };
          customPackages = (import ./pkgs { inherit pkgs prev; }) // {
            inherit (pkgs) luciole umbriel;
          };
          # Both Tern variants install bin/tern.
          packageNames = builtins.filter (
            name:
              !(builtins.elem name [ "hakone" "iets-classic" "luciole" "tern-headless" "umbriel" ])
              && nixpkgs.lib.meta.availableOn pkgs.stdenv.hostPlatform customPackages.${name}
          ) (builtins.attrNames customPackages);
        in
        customPackages
        // {
          all = pkgs.symlinkJoin {
            name = "all-packages";
            paths = map (name: customPackages.${name}) packageNames;
          };
          default = customPackages.opencode;
        }
      );

      checks = forAllSystems (
        system:
        let
          pkgs = import nixpkgs {
            inherit system;
            overlays = [ self.overlays.default ];
          };

          nixosTest = nixpkgs.lib.nixosSystem {
            inherit system;
            modules = [
              self.nixosModules.rclone
              {
                nixpkgs.overlays = [ self.overlays.default ];

                programs.rclone = {
                  enable = true;
                  settings.vfs-cache-mode = "full";
                };

                services.rclone = {
                  mounts.media = {
                    enable = true;
                    remote = "media:";
                    mountPoint = "/mnt/media";
                    settings.allow-other = true;
                  };

                  serve.webdav = {
                    enable = true;
                    protocol = "webdav";
                    remote = "media:";
                    settings."cache-dir" = "/mnt/rclone-cache";
                  };

                  serve.ftp = {
                    enable = true;
                    protocol = "ftp";
                    remote = "media:";
                  };

                  rcd.main.enable = true;

                  jobs.backup = {
                    enable = true;
                    command = "sync";
                    arguments = [
                      "/srv/data"
                      "backup:data"
                    ];
                    onCalendar = "daily";
                  };
                };
              }
            ];
          };

          homeTest = home-manager.lib.homeManagerConfiguration {
            inherit pkgs;
            modules = [
              self.homeManagerModules.rclone
              {
                home.username = "rclone-test";
                home.homeDirectory = "/home/rclone-test";
                home.stateVersion = "25.05";

                programs.rclone = {
                  enable = true;
                  settings.vfs-cache-mode = "full";
                };

                services.rclone = {
                  mounts.media = {
                    enable = true;
                    remote = "media:";
                    mountPoint = "%h/mnt/media";
                  };

                  serve.webdav = {
                    enable = true;
                    protocol = "webdav";
                    remote = "media:";
                  };

                  serve.ftp = {
                    enable = true;
                    protocol = "ftp";
                    remote = "media:";
                  };

                  rcd.main.enable = true;

                  jobs.backup = {
                    enable = true;
                    command = "sync";
                    arguments = [
                      "%h/data"
                      "backup:data"
                    ];
                    onCalendar = "daily";
                  };
                };
              }
            ];
          };
        in
        {
          rclone-modules =
            pkgs.runCommand "rclone-modules-check"
              {
                nixosMount = nixosTest.config.systemd.services."rclone-mount-media".serviceConfig.ExecStart;
                nixosVfsMode =
                  nixosTest.config.systemd.services."rclone-mount-media".environment.RCLONE_VFS_CACHE_MODE;
                nixosTimer = nixosTest.config.systemd.timers."rclone-job-backup".timerConfig.OnCalendar;
                nixosFuseAllowOther = if nixosTest.config.programs.fuse.userAllowOther then "true" else "false";
                nixosMountType = nixosTest.config.systemd.services."rclone-mount-media".serviceConfig.Type;
                nixosMountSuccess =
                  nixosTest.config.systemd.services."rclone-mount-media".serviceConfig.SuccessExitStatus;
                nixosWebdavType = nixosTest.config.systemd.services."rclone-serve-webdav".serviceConfig.Type;
                nixosWebdavCacheDir =
                  nixosTest.config.systemd.services."rclone-serve-webdav".environment.RCLONE_CACHE_DIR;
                nixosWebdavMounts =
                  nixosTest.config.systemd.services."rclone-serve-webdav".unitConfig.RequiresMountsFor;
                nixosFtpType = nixosTest.config.systemd.services."rclone-serve-ftp".serviceConfig.Type;
                nixosRcdSuccess =
                  nixosTest.config.systemd.services."rclone-rcd-main".serviceConfig.SuccessExitStatus;
                homeMount =
                  builtins.head
                    homeTest.config.systemd.user.services."rclone-mount-media".Service.ExecStart;
                homeTimer = homeTest.config.systemd.user.timers."rclone-job-backup".Timer.OnCalendar;
                homeMountType = homeTest.config.systemd.user.services."rclone-mount-media".Service.Type;
                homeMountSuccess =
                  homeTest.config.systemd.user.services."rclone-mount-media".Service.SuccessExitStatus;
                homeWebdavType = homeTest.config.systemd.user.services."rclone-serve-webdav".Service.Type;
                homeFtpType = homeTest.config.systemd.user.services."rclone-serve-ftp".Service.Type;
                homeRcdSuccess = homeTest.config.systemd.user.services."rclone-rcd-main".Service.SuccessExitStatus;
              }
              ''
                test "$nixosVfsMode" = "full"
                test "$nixosTimer" = "daily"
                test "$homeTimer" = "daily"
                test "$nixosFuseAllowOther" = "true"
                test "$nixosMountType" = "notify"
                test "$nixosMountSuccess" = "143"
                test "$nixosWebdavType" = "notify"
                test "$nixosWebdavCacheDir" = "/mnt/rclone-cache"
                test "$nixosWebdavMounts" = "/mnt/rclone-cache"
                test "$nixosFtpType" = "simple"
                test "$nixosRcdSuccess" = "143"
                test "$homeMountType" = "notify"
                test "$homeMountSuccess" = "143"
                test "$homeWebdavType" = "notify"
                test "$homeFtpType" = "simple"
                test "$homeRcdSuccess" = "143"
                case "$nixosMount" in
                  *"rclone mount media: /mnt/media"*) ;;
                  *) exit 1 ;;
                esac
                case "$homeMount" in
                  *"rclone mount media: %h/mnt/media"*) ;;
                  *) exit 1 ;;
                esac
                touch "$out"
              '';
        }
      );

    };
}
