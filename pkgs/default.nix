{ pkgs, prev }:

let
  githubReleaseBinary = pkgs.callPackage ../lib/github-release-binary.nix { };
  gpuiApp = pkgs.callPackage ../lib/gpui-app.nix { };
in
{
  aria2 = pkgs.callPackage ./aria2 { };

  bun = pkgs.callPackage ./bun { };

  codeforge = pkgs.callPackage ./codeforge {
    inherit githubReleaseBinary;
  };

  gost = pkgs.callPackage ./gost { };

  hydra = pkgs.callPackage ./hydra {
    inherit githubReleaseBinary;
  };

  iets = pkgs.callPackage ./iets { };

  iets-classic = pkgs.callPackage ./iets/classic.nix { };

  rclone = pkgs.callPackage ./rclone { };

  restic = pkgs.callPackage ./restic { };

  sonora = pkgs.callPackage ./sonora {
    inherit gpuiApp;
  };

  # The custom binary patches are x86-specific. On ARM use the upstream,
  # unmodified Sublime Text package (normal licensing applies).
  sublime =
    if pkgs.stdenv.hostPlatform.isAarch64 then prev.sublime4 else pkgs.callPackage ./sublime { };

  opencode = pkgs.callPackage ./opencode { };

  pdfcraft = pkgs.callPackage ./pdfcraft { };

  mcontrolcenter = pkgs.callPackage ./mcontrolcenter { };

  nordvpn = pkgs.callPackage ./nordvpn { };

  brave = pkgs.callPackage ./brave { };

  foliate = pkgs.callPackage ./foliate { };

  fluxdown = pkgs.callPackage ./fluxdown {
    inherit gpuiApp;
  };

  tern = pkgs.callPackage ./tern {
    inherit gpuiApp;
  };

  tern-headless = pkgs.callPackage ./tern/headless.nix { };

  hakone = pkgs.callPackage ./hakone { };

  zed-editor = pkgs.callPackage ./zed-editor {
    inherit gpuiApp;
  };

  zjstatus = pkgs.callPackage ./zjstatus { };

  ida-pro = pkgs.callPackage ./ida-pro { };
}
