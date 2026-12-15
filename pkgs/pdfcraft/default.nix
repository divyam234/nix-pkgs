{
  lib,
  stdenv,
  stdenvNoCC,
  githubReleaseSource,
  autoPatchelfHook,
  makeBinaryWrapper,
  dbus,
  fontconfig,
  libGL,
  libx11,
  libxcb,
  libxcursor,
  libxi,
  libxrandr,
  libxkbcommon,
  vulkan-loader,
  wayland,
  xdg-utils,
  zenity,
}:

let
  # Keep pinned until the rendering regression is fixed:
  # https://github.com/storytold/pdfcraft/issues/350
  # Intentionally excluded from updates.yml.
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "storytold/pdfcraft";
    })
    version
    sources
    source
    src
    ;
  runtimeLibs = [
    dbus
    fontconfig
    libGL
    libx11
    libxcb
    libxcursor
    libxi
    libxrandr
    libxkbcommon
    vulkan-loader
    wayland
    stdenv.cc.cc.lib
  ];
in
stdenvNoCC.mkDerivation {
  pname = "pdfcraft";
  inherit version;

  inherit src;

  sourceRoot = lib.removeSuffix ".tar.gz" source.asset;
  dontConfigure = true;
  dontBuild = true;
  nativeBuildInputs = [
    autoPatchelfHook
    makeBinaryWrapper
  ];
  buildInputs = runtimeLibs;

  installPhase = ''
    runHook preInstall

    mkdir -p $out/bin
    install -m755 bin/pdfcraft bin/pdfcraft-cli $out/bin/
    cp -r share $out/share
    substituteInPlace $out/share/applications/ai.storyteller.pdfcraft.desktop \
      --replace-fail 'Exec=pdfcraft %U' "Exec=$out/bin/pdfcraft %U" \
      --replace-fail 'TryExec=pdfcraft' "TryExec=$out/bin/pdfcraft"

    runHook postInstall
  '';

  postFixup = ''
    wrapProgram $out/bin/pdfcraft \
      --prefix LD_LIBRARY_PATH : ${lib.makeLibraryPath runtimeLibs} \
      --suffix PATH : ${
        lib.makeBinPath [
          xdg-utils
          zenity
        ]
      }
  '';

  meta = {
    description = "Native PDF reader and editor with a command-line interface";
    homepage = "https://github.com/storytold/pdfcraft";
    license = with lib.licenses; [
      mit
      asl20
    ];
    mainProgram = "pdfcraft";
    platforms = builtins.attrNames sources;
  };
}
