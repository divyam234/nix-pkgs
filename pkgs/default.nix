{
  pkgs,
  prev,
  crane,
  rustToolchain,
}:

let
  helpers = {
    craneLib = (crane.mkLib pkgs).overrideToolchain (_: rustToolchain);
    githubReleaseBinary = pkgs.callPackage ../lib/github-release-binary.nix {
      inherit (helpers) githubReleaseSource;
    };
    githubReleaseSource = pkgs.callPackage ../lib/github-release-source.nix { };
    gpuiApp = pkgs.callPackage ../lib/gpui-app.nix { };
  };

  callPackage =
    path: pkgs.callPackage path (builtins.intersectAttrs (builtins.functionArgs (import path)) helpers);

  directories = prev.lib.filterAttrs (
    name: type: type == "directory" && builtins.pathExists (./. + "/${name}/default.nix")
  ) (builtins.readDir ./.);

  packages = builtins.mapAttrs (name: _: callPackage (./. + "/${name}/default.nix")) directories;
in
packages
// {
  # Alternate entry points and platform-specific exceptions.
  tern-headless = callPackage ./tern/headless.nix;
  sublime = if pkgs.stdenv.hostPlatform.isAarch64 then prev.sublime4 else packages.sublime;
}
