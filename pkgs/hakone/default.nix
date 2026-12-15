{
  lib,
  stdenv,
  callPackage,
  fetchurl,
  meson,
  ninja,
  pkg-config,
  python3,
  flex,
  bison,
  gettext,
  lua5_4,
  wayland-scanner,
  spirv-tools,
  qt6,
  kdePackages,
  patchelf,
  makeWrapper,
  runCommand,
  alsa-lib,
  avahi,
  cairo,
  dav1d,
  dbus,
  faad2,
  ffmpeg,
  flac,
  fontconfig,
  freefont_ttf,
  freetype,
  fribidi,
  gnutls,
  harfbuzz,
  libGL,
  libarchive,
  libass,
  libbluray,
  libcddb,
  libdvbpsi,
  libdvdnav,
  libebml,
  libgcrypt,
  libgpg-error,
  libjpeg,
  libmatroska,
  libogg,
  libopus,
  libplacebo,
  libpng,
  libpulseaudio,
  librsvg,
  libsamplerate,
  libsecret,
  libssh2,
  libtheora,
  libva,
  libvorbis,
  libxml2,
  libxcb,
  libxcb-keysyms,
  libxkbcommon,
  libx11,
  libxext,
  libxinerama,
  libxpm,
  libsm,
  live555,
  mpg123,
  ncurses,
  pipewire,
  samba,
  speex,
  srt,
  sqlite,
  systemdLibs,
  taglib,
  vulkan-headers,
  vulkan-loader,
  wayland,
  wayland-protocols,
  zlib,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) rev;
  src = fetchurl {
    url = "https://github.com/hakone-org/hakone/archive/${rev}.tar.gz";
    inherit (builtins.fromJSON (builtins.readFile ./source.json)) hash;
  };
  # Use the media-library patches from the exact same source revision.
  patchDir = runCommand "hakone-medialibrary-patches" { } ''
    mkdir -p "$out"
    tar -xzf ${src} --strip-components=4 -C "$out" \
      hakone-${rev}/contrib/src/medialibrary
  '';
  medialibrary = callPackage ./medialibrary.nix { inherit patchDir; };
  hakone = stdenv.mkDerivation (finalAttrs: {
    pname = "hakone-unwrapped";
    inherit (builtins.fromJSON (builtins.readFile ./source.json)) version;
    inherit src rev;

    sourceRoot = "hakone-${finalAttrs.rev}";

    nativeBuildInputs = [
      meson
      ninja
      pkg-config
      python3
      flex
      bison
      gettext
      lua5_4
      wayland-scanner
      # Let qsb find spirv-opt so the Qt shaders get optimized.
      spirv-tools
      qt6.wrapQtAppsHook
      qt6.qttools
      patchelf
    ];

    buildInputs = [
      alsa-lib
      avahi
      cairo
      dav1d
      dbus
      faad2
      ffmpeg
      flac
      fontconfig
      freetype
      fribidi
      gnutls
      harfbuzz
      libGL
      libarchive
      libass
      libbluray
      libcddb
      libdvbpsi
      libdvdnav
      libdvdnav.libdvdread
      libebml
      libgcrypt
      libgpg-error
      libjpeg
      libmatroska
      libogg
      libopus
      libplacebo
      libpng
      libpulseaudio
      librsvg
      libsamplerate
      libsecret
      libssh2
      libtheora
      libva
      libvorbis
      libxml2
      libxcb
      libxcb-keysyms
      libxkbcommon
      libx11
      libxext
      libxinerama
      libxpm
      libsm
      live555
      lua5_4
      medialibrary
      mpg123
      ncurses
      pipewire
      samba
      speex
      srt
      sqlite
      systemdLibs
      taglib
      vulkan-headers
      vulkan-loader
      wayland
      wayland-protocols
      zlib
      qt6.qtbase
      qt6.qtdeclarative
      qt6.qtimageformats
      qt6.qtsvg
      qt6.qtwayland
      qt6.qtshadertools
      kdePackages.kwindowsystem
    ];

    strictDeps = true;

    postPatch = ''
      patchShebangs buildsystem modules/gui/qt/scripts extras/package/release
      substituteInPlace modules/text_renderer/freetype/platform_fonts.h \
        --replace-fail \
          /usr/share/fonts/truetype/freefont \
          ${freefont_ttf}/share/fonts/truetype
    '';

    # nixpkgs defaults to auto_features=enabled, which makes optional probes
    # (AArch64 branch protection, every optional codec) hard errors.
    mesonAutoFeatures = "auto";
    mesonBuildType = "release";

    mesonFlags = [
      "-Dqt=enabled"
      # Keep media-library support, but omit the Rust/WASM add-on worker.
      "-Daddon-runtime=disabled"
      "-Daddon_manager=false"
      "-Dmedialibrary=enabled"
      "-Drust=disabled"
      "-Dlua=enabled"
      "-Dnls=enabled"
      "-Dxcb=enabled"
      "-Dwayland=enabled"
      "-Ddbus=enabled"
      "-Dupdate-check=disabled"
      "-Dskins2=disabled"
      "-Dzvbi=disabled"
      "-Dchromecast=disabled" # protobuf/abseil headers need C++20; VLC builds as C++17
      "-Dtests=disabled"
    ];

    installPhase = ''
      runHook preInstall

      meson install --no-rebuild

      # Install upstream desktop entries and icons without VLC renaming.
      srcroot="$NIX_BUILD_TOP/$sourceRoot"
      mimetypes="$(sed 's/\s*#.*$//g' "$srcroot/share/hakone.desktop.mimetypes" | grep -v '^$' | tr '\n' ';')"
      mkdir -p $out/share/applications
      for template in "$srcroot"/share/hakone*.desktop.in; do
        name="$(basename "$template" .in)"
        sed -e "s,@bindir@,$out/bin,g" -e "s,@MIMETYPES@,$mimetypes,g" \
          "$template" > "$out/share/applications/$name"
      done
      for sz in 16x16 32x32 48x48 128x128 256x256; do
        if [ -f "$srcroot/share/icons/$sz/hakone.png" ]; then
          install -Dm444 "$srcroot/share/icons/$sz/hakone.png" \
            $out/share/icons/hicolor/$sz/apps/hakone.png
        fi
      done
      install -Dm444 "$srcroot/share/icons/hakone.svg" \
        $out/share/icons/hicolor/scalable/apps/hakone.svg

      runHook postInstall
    '';

    postFixup = ''
      # The xcb plugins link libvlc_xcb_events.so from $out/lib/vlc, which is
      # not in their RUNPATH, so they fail to load without this.
      for f in $out/lib/vlc/plugins/video_output/libxcb_*_plugin.so; do
        if [ -f "$f" ]; then
          patchelf --add-rpath $out/lib/vlc "$f"
        fi
      done

      # Generate the cache after patching, with the timestamps Nix stores.
      find $out/lib/vlc/plugins -type f -exec touch -d @1 '{}' +
      $out/libexec/vlc/vlc-cache-gen $out/lib/vlc/plugins
      test -s $out/lib/vlc/plugins/plugins.dat
    '';

    meta = {
      description = "Hakone media player with media-library support, without add-ons";
      homepage = "https://github.com/hakone-org/hakone";
      license = with lib.licenses; [
        gpl2Plus
        lgpl21Plus
      ];
      mainProgram = "hakone";
      platforms = lib.platforms.linux;
    };
  });

  # Keep libraries, plugins and data private so stable VLC can share a profile.
  # The public wrapper also enables MPRIS for media keys and playerctl.
in
runCommand "hakone-${hakone.version}"
  {
    pname = "hakone";
    inherit (hakone) version meta;
    nativeBuildInputs = [ makeWrapper ];
    passthru = {
      unwrapped = hakone;
      inherit medialibrary;
    };
  }
  ''
    makeWrapper ${hakone}/bin/hakone $out/bin/hakone --add-flags "--extraintf dbus"

    mkdir -p $out/share/applications
    cp ${hakone}/share/applications/*.desktop $out/share/applications/
    substituteInPlace $out/share/applications/*.desktop \
      --replace-fail '${hakone}/bin/hakone' "$out/bin/hakone"
    ln -s ${hakone}/share/icons $out/share/icons
  ''
