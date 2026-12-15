{
  lib,
  stdenvNoCC,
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
stdenvNoCC.mkDerivation {
  pname = "iets";
  inherit version;

  inherit src;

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
