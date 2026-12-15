{
  lib,
  githubReleaseSource,
  gpuiApp,
  nodejs,
  alsa-lib,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "zed-industries/zed";
    })
    version
    sources
    src
    ;

in
gpuiApp {
  pname = "zed-editor";
  inherit version;

  inherit src;

  sourceRoot = "zed.app";

  binaryPath = "libexec/zed-editor";
  extraWrapperArgs = [
    "--suffix"
    "PATH"
    ":"
    (lib.makeBinPath [ nodejs ])
  ];
  buildInputs = [ alsa-lib ];

  installPhase = ''
    runHook preInstall

    install -Dm755 libexec/zed-editor $out/libexec/zed-editor
    install -Dm755 bin/zed $out/bin/zed

    install -Dm644 share/icons/hicolor/1024x1024/apps/zed.png $out/share/icons/hicolor/512x512@2/apps/zed.png
    install -Dm644 share/icons/hicolor/512x512/apps/zed.png $out/share/icons/hicolor/512x512/apps/zed.png

    install -Dm644 share/applications/dev.zed.Zed.desktop $out/share/applications/dev.zed.Zed.desktop

    mkdir -p $out/lib
    cp -r lib/* $out/lib/

    runHook postInstall
  '';

  meta = {
    description = "High-performance, multiplayer code editor from the creators of Atom and Tree-sitter";
    homepage = "https://zed.dev";
    license = lib.licenses.gpl3Only;
    maintainers = [ ];
    mainProgram = "zed";
    platforms = builtins.attrNames sources;
  };
}
