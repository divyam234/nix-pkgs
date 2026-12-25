{
  lib,
  stdenv,
  githubReleaseSource,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "numtide/iets";
    })
    version
    sources
    src
    ;
in
stdenv.mkDerivation {
  pname = "iets";
  inherit version src;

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
    description = "Fast Nix evaluator";
    homepage = "https://github.com/numtide/iets";
    license = lib.licenses.lgpl21Plus;
    mainProgram = "iets";
    platforms = builtins.attrNames sources;
    maintainers = [ ];
  };
}
