{
  lib,
  stdenv,
  fetchFromGitHub,
  cmake,
  ninja,
  pkg-config,
  qt6,
  libvlc,
  ffmpeg,
}:

let
  metadata = builtins.fromJSON (builtins.readFile ./source.json);
  inherit (metadata) version rev hash;

  src = fetchFromGitHub {
    owner = "stanotermans";
    repo = "vlcmediaplayerv2";
    inherit rev hash;
  };
in
stdenv.mkDerivation {
  pname = "vela-player";
  inherit version src;

  sourceRoot = "source/qt";

  nativeBuildInputs = [
    cmake
    ninja
    pkg-config
    qt6.qtshadertools
    qt6.wrapQtAppsHook
  ];

  buildInputs = with qt6; [
    qtbase
    qtdeclarative
    qtimageformats
    qtmultimedia
    qtspeech
    qtshadertools
    qtsvg
    qtwayland
  ];

  cmakeFlags = [ "-DCMAKE_BUILD_TYPE=Release" ];

  postPatch = ''
    # Build without whisper.cpp / live subtitles support.
    substituteInPlace CMakeLists.txt \
      --replace-fail 'if(NOT ANDROID)' 'if(FALSE AND NOT ANDROID)'
  '';

  qtWrapperArgs = [
    "--set VLCR_VLC ${libvlc}"
    "--set VLCR_FFMPEG ${ffmpeg}/bin/ffmpeg"
    "--set VLC_PLUGIN_PATH ${libvlc}/lib/vlc/plugins"
  ];

  installPhase = ''
    runHook preInstall

    # Nix's CMake hook leaves the phase in the build directory.
    cd ..
    install -Dm755 build/vela-player "$out/bin/vela-player"
    install -Dm644 packaging/linux/vela-player.desktop "$out/share/applications/vela-player.desktop"
    install -Dm644 assets/icon-512.png "$out/share/icons/hicolor/512x512/apps/vela-player.png"
    install -Dm644 ../app/assets/FluidR3Mono_GM.sf3 "$out/bin/assets/FluidR3Mono_GM.sf3"

    runHook postInstall
  '';

  meta = {
    description = "Modern desktop media player built with Qt and libVLC";
    homepage = "https://github.com/stanotermans/vlcmediaplayerv2";
    license = lib.licenses.mit;
    mainProgram = "vela-player";
    platforms = lib.platforms.linux;
  };
}
