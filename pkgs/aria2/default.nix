{
  lib,
  stdenvNoCC,
  fetchurl,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources releaseTag;

  source =
    sources.${stdenvNoCC.hostPlatform.system}
      or (throw "aria2 is not packaged for ${stdenvNoCC.hostPlatform.system}");
in
stdenvNoCC.mkDerivation {
  pname = "aria2";
  inherit version;

  src = fetchurl {
    url = "https://github.com/antman666/Aria2-Pro-Core/releases/download/${releaseTag}/${source.asset}";
    inherit (source) hash;
  };

  sourceRoot = ".";

  dontConfigure = true;
  dontBuild = true;

  installPhase = ''
    runHook preInstall
    install -Dm755 aria2c "$out/bin/aria2c"
    runHook postInstall
  '';

  meta = {
    description = "Aria2 static binary with enhanced feature patches";
    homepage = "https://github.com/antman666/Aria2-Pro-Core";
    license = lib.licenses.gpl3Plus;
    maintainers = [ ];
    mainProgram = "aria2c";
    platforms = builtins.attrNames sources;
  };
}
