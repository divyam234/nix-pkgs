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
  src = fetchurl release.sources.${stdenv.hostPlatform.system};
}
