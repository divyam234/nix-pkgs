{
  lib,
  stdenv,
  githubReleaseSource,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "go-gost/gost";
    })
    version
    sources
    src
    ;
in
stdenv.mkDerivation {
  pname = "gost";
  inherit version;

  inherit src;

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
