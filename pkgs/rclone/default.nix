{
  lib,
  stdenv,
  githubReleaseSource,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "divyam234/nix-pkgs";
      tagPrefix = "rclone-v";
    })
    version
    sources
    source
    src
    ;
in
stdenv.mkDerivation {
  pname = "rclone";
  inherit version;

  inherit src;

  sourceRoot = (lib.removeSuffix ".tar.gz" source.asset);

  dontConfigure = true;
  dontBuild = true;

  installPhase = ''
    runHook preInstall

    install -Dm755 rclone "$out/bin/rclone"
    install -Dm644 rclone.1 "$out/share/man/man1/rclone.1"

    runHook postInstall
  '';

  meta = {
    description = "Rclone fork from tgdrive";
    homepage = "https://github.com/tgdrive/rclone";
    license = lib.licenses.mit;
    maintainers = [ ];
    mainProgram = "rclone";
    platforms = builtins.attrNames sources;
  };
}
