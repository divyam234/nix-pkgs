{
  description = "Personal Nix package flake for newer GitHub release packages";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    crane.url = "github:ipetkov/crane";
    rust-overlay = {
      url = "github:oxalica/rust-overlay";
      inputs.nixpkgs.follows = "nixpkgs";
    };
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
      crane,
      rust-overlay,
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
        let
          rustPkgs = import nixpkgs {
            system = final.stdenv.hostPlatform.system;
            overlays = [ (import rust-overlay) ];
          };
          rustToolchain = rustPkgs.rust-bin.stable.latest.default;
        in
        (import ./pkgs {
          pkgs = final;
          inherit prev crane rustToolchain;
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
          config.allowUnfreePredicate =
            pkg:
            builtins.elem (nixpkgs.lib.getName pkg) [
              "sublimetext4"
              "sublimetext4-bin"
            ];
          prev = import nixpkgs { inherit system config; };
          pkgs = import nixpkgs {
            inherit system config;
            overlays = [ self.overlays.default ];
          };
          customPackages = self.overlays.default pkgs prev;
          # Both Tern variants install bin/tern. FluxDown and Vela Player are
          # excluded from the aggregate check build because they are full
          # source builds.
          packageNames = builtins.filter (
            name:
            !(builtins.elem name [
              "fluxdown"
              "luciole"
              "tern-headless"
              "umbriel"
              "vela-player"
            ])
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
        import ./checks {
          inherit
            self
            nixpkgs
            home-manager
            system
            ;
        }
      );

    };
}
