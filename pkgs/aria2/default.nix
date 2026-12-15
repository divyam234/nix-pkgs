{
  lib,
  stdenvNoCC,
  githubReleaseSource,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "antman666/Aria2-Pro-Core";
    })
    version
    sources
    src
    ;
in
stdenvNoCC.mkDerivation {
  pname = "aria2";
  inherit version;

  inherit src;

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
