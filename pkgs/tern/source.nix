{ fetchurl, stdenvNoCC }:
let
  inherit (import ./release.nix) version sources;
  system = stdenvNoCC.hostPlatform.system;
  source = sources.${system} or (throw "tern is not packaged for ${system}");
in
{
  inherit version;
  src = fetchurl {
    inherit (source) url hash;
  };
}
