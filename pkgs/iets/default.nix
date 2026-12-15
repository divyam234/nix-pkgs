{
  lib,
  stdenvNoCC,
  fetchurl,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources;

  source =
    sources.${stdenvNoCC.hostPlatform.system}
      or (throw "iets is not packaged for ${stdenvNoCC.hostPlatform.system}");
in
stdenvNoCC.mkDerivation {
  pname = "iets";
  inherit version;

  src = fetchurl {
    url = "https://github.com/numtide/iets/releases/download/v${version}/${source.asset}";
    inherit (source) hash;
  };

  dontUnpack = true;
  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;

  installPhase = ''
    runHook preInstall

    install -Dm755 "$src" "$out/bin/iets"

    runHook postInstall
  '';

  meta = {
    description = "Nix client reimplemented in Rust";
    homepage = "https://github.com/numtide/iets";
    license = lib.licenses.lgpl21Plus;
    mainProgram = "iets";
    platforms = builtins.attrNames sources;
  };
}
