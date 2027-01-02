{
  lib,
  githubReleaseSource,
  gpuiApp,
  fontconfig,
  freetype,
  libx11,
  mpv-unwrapped,
  openssl,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "tgdrive/teldrive-gpui";
    })
    version
    sources
    src
    ;
in
gpuiApp {
  pname = "teldrive-desktop";
  inherit version src;

  dontConfigure = true;
  dontBuild = true;
  binaryPath = "bin/teldrive-desktop";

  buildInputs = [
    fontconfig
    freetype
    libx11
    mpv-unwrapped
    openssl
  ];

  installPhase = ''
    runHook preInstall

    install -Dm755 teldrive-gpui "$out/bin/teldrive-desktop"
    install -Dm644 io.github.tgdrive.teldrive.desktop \
      "$out/share/applications/io.github.tgdrive.teldrive.desktop"
    substituteInPlace "$out/share/applications/io.github.tgdrive.teldrive.desktop" \
      --replace-fail 'Exec=teldrive-gpui' "Exec=$out/bin/teldrive-desktop"
    mkdir -p "$out/share/icons"
    cp -r icons/hicolor "$out/share/icons/"

    runHook postInstall
  '';

  meta = {
    description = "Native GPUI desktop client for Teldrive";
    homepage = "https://github.com/tgdrive/teldrive-gpui";
    license = lib.licenses.asl20;
    mainProgram = "teldrive-desktop";
    platforms = builtins.attrNames sources;
  };
}
