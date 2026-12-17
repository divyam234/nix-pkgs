{
  antigravity-cli,
  lib,
  fetchurl,
  stdenv,
}:
let
  release = lib.importJSON ./sources.json;
in
antigravity-cli.overrideAttrs {
  inherit (release) version;
  src = fetchurl {
    inherit (release.sources.${stdenv.hostPlatform.system}) url hash;
  };
}
