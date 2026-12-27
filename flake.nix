{
  description = "Personal Nix package flake for newer GitHub release packages";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
    luciole = {
      url = "github:noctalia-dev/luciole/v1.3.0";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    umbriel = {
      url = "github:noctalia-dev/umbriel/v1.1.0";
      inputs.nixpkgs.follows = "nixpkgs";
    };
  };

  outputs =
    {
      self,
      nixpkgs,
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

      packages = forAllSystems (
        system:
        let
          config.allowUnfree = true;
          prev = import nixpkgs { inherit system config; };
          pkgs = import nixpkgs {
            inherit system config;
            overlays = [ self.overlays.default ];
          };
          customPackages = self.overlays.default pkgs prev;
          availablePackages = nixpkgs.lib.filterAttrs (
            _name: pkg: nixpkgs.lib.meta.availableOn pkgs.stdenv.hostPlatform pkg
          ) customPackages;
          # Both Tern variants install bin/tern.
          packageNames = builtins.filter (
            name:
            !(builtins.elem name [
              "aria2"
              "luciole"
              "nordvpn"
              "tern-headless"
              "umbriel"
            ])
          ) (builtins.attrNames availablePackages);
        in
        availablePackages
        // {
          all = pkgs.symlinkJoin {
            name = "all-packages";
            paths = map (name: availablePackages.${name}) packageNames;
          };
          default = customPackages.opencode;
        }
      );

    };
}
