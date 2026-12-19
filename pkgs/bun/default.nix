{
  bun,
  lib,
  fetchurl,
  stdenvNoCC,
}:
let
  inherit (lib.importJSON ./source.json) version sources;
in
bun.overrideAttrs (
  finalAttrs: previousAttrs: {
    inherit version;
    src = finalAttrs.passthru.sources.${stdenvNoCC.hostPlatform.system};

    passthru = previousAttrs.passthru // {
      sources = lib.mapAttrs (
        _: source:
        fetchurl {
          url = "https://github.com/oven-sh/bun/releases/download/bun-v${version}/${source.asset}";
          inherit (source) hash;
        }
      ) sources;
    };

    meta = previousAttrs.meta // {
      platforms = builtins.attrNames sources;
    };
  }
)
