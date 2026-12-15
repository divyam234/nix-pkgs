{
  lib,
  fetchurl,
  stdenvNoCC,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources;
in
stdenvNoCC.mkDerivation {
  pname = "zjstatus";
  inherit version;

  src = fetchurl {
    url = "https://github.com/dj95/zjstatus/releases/download/v${version}/${sources.zjstatus.asset}";
    inherit (sources.zjstatus) hash;
  };

  srcZjframes = fetchurl {
    url = "https://github.com/dj95/zjstatus/releases/download/v${version}/${sources.zjframes.asset}";
    inherit (sources.zjframes) hash;
  };

  dontUnpack = true;
  dontBuild = true;
  dontConfigure = true;

  installPhase = ''
    runHook preInstall
    install -Dm644 $src $out/bin/zjstatus.wasm
    install -Dm644 $srcZjframes $out/bin/zjframes.wasm
    runHook postInstall
  '';

  meta = {
    description = "A configurable statusbar plugin for zellij";
    homepage = "https://github.com/dj95/zjstatus";
    license = lib.licenses.mit;
    platforms = lib.platforms.linux;
  };
}
