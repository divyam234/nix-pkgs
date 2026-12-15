{
  lib,
  stdenv,
  fetchurl,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources;

  source =
    sources.${stdenv.hostPlatform.system}
      or (throw "gost is not packaged for ${stdenv.hostPlatform.system}");
in
stdenv.mkDerivation {
  pname = "gost";
  inherit version;

  src = fetchurl {
    url = "https://github.com/go-gost/gost/releases/download/v${version}/${source.asset}";
    inherit (source) hash;
  };

  sourceRoot = ".";

  dontConfigure = true;
  dontBuild = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 gost "$out/bin/gost"
    runHook postInstall
  '';

  meta = {
    description = "GO Simple Tunnel - a simple tunnel written in Golang";
    homepage = "https://github.com/go-gost/gost";
    license = lib.licenses.mit;
    maintainers = [ ];
    mainProgram = "gost";
    platforms = builtins.attrNames sources;
  };
}
