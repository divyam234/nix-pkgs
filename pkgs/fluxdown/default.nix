{
  lib,
  githubReleaseSource,
  gpuiApp,
  gtk3,
  libayatana-appindicator,
  wrapGAppsHook3,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "zerx-lab/FluxDown";
    })
    version
    sources
    src
    ;
in
gpuiApp {
  pname = "fluxdown";
  inherit version;

  inherit src;

  sourceRoot = "FluxDown-${version}-linux-x64";
  dontConfigure = true;
  dontBuild = true;
  binaryPath = "bin/fluxdown-desktop";
  nativeBuildInputs = [ wrapGAppsHook3 ];
  buildInputs = [
    gtk3
    libayatana-appindicator
  ];

  installPhase = ''
    runHook preInstall

    for binary in fluxdown-desktop fluxdown-agent fluxdownd fluxdown_nmh; do
      install -Dm755 "$binary" "$out/bin/$binary"
    done
    install -Dm644 com.fluxdown.app.desktop $out/share/applications/com.fluxdown.app.desktop
    install -Dm644 com.fluxdown.app.png $out/share/pixmaps/com.fluxdown.app.png
    substituteInPlace $out/share/applications/com.fluxdown.app.desktop \
      --replace-fail 'Exec=fluxdown-desktop' "Exec=$out/bin/fluxdown-desktop"

    runHook postInstall
  '';

  meta = {
    description = "Native multi-protocol download manager";
    homepage = "https://github.com/zerx-lab/FluxDown";
    license = lib.licenses.agpl3Only;
    mainProgram = "fluxdown-desktop";
    platforms = builtins.attrNames sources;
  };
}
