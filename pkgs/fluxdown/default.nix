{
  lib,
  craneLib,
  fetchFromGitHub,
  pkg-config,
  cmake,
  clang,
  makeWrapper,
  wrapGAppsHook3,
  autoPatchelfHook,
  alsa-lib,
  dbus,
  fontconfig,
  freetype,
  glib,
  gtk3,
  libayatana-appindicator,
  libGL,
  libdrm,
  libglvnd,
  libnotify,
  libsecret,
  libx11,
  libxcb,
  libxkbcommon,
  openssl,
  perl,
  sqlite,
  vulkan-headers,
  vulkan-loader,
  wayland,
  xdo,
  xkeyboard_config,
  zstd,
}:

let
  metadata = builtins.fromJSON (builtins.readFile ./source.json);
  inherit (metadata) version rev hash;

  src = fetchFromGitHub {
    owner = "zerx-lab";
    repo = "FluxDown";
    inherit rev hash;
  };

  # quickjs-jit-sys copies its bundled QuickJS 0444 sources into OUT_DIR and
  # then writes the patched result in place. Nix store sources are read-only,
  # so make its patcher unlink the target before rewriting it.
  cargoVendorDir = craneLib.vendorCargoDeps {
    inherit src;
    overrideVendorCargoPackage =
      p: drv:
      if p.name == "quickjs-jit-sys" then
        drv.overrideAttrs (old: {
          postInstall = (old.postInstall or "") + ''
            chmod u+w "$out/build_support/patch.rs"
            substituteInPlace "$out/build_support/patch.rs" \
              --replace-fail 'fs::write(path, canonical)?;' 'let _ = fs::remove_file(&path); fs::write(path, canonical)?;' \
              --replace-fail 'fs::write(root.join(path), output)?;' 'let target = root.join(path); let _ = fs::remove_file(&target); fs::write(target, output)?;'
          '';
        })
      else
        drv;
  };

  runtimeLibraries = [
    alsa-lib
    dbus
    fontconfig
    freetype
    glib
    gtk3
    libayatana-appindicator
    libdrm
    libGL
    libglvnd
    libnotify
    libsecret
    libx11
    libxcb
    libxkbcommon
    openssl
    sqlite
    vulkan-loader
    wayland
    xdo
    zstd
  ];
  runtimePath = lib.makeLibraryPath runtimeLibraries;
  binaries = [
    "fluxdown-desktop"
    "fluxdown-agent"
    "fluxdownd"
    "fluxdown_nmh"
  ];

  commonArgs = {
    pname = "fluxdown";
    inherit version src cargoVendorDir;
    strictDeps = true;

    nativeBuildInputs = [
      clang
      cmake
      perl
      pkg-config
    ];
    buildInputs = runtimeLibraries ++ [
      vulkan-headers
    ];

    cargoExtraArgs = lib.concatStringsSep " " [
      "--locked"
      "-p"
      "fluxdown_ui_app"
      "-p"
      "fluxdown_agent"
      "-p"
      "fluxdown_daemon"
      "-p"
      "fluxdown_nmh"
      "--features"
      "fluxdown_agent/desktop"
      "--bins"
    ];
    env.FLUXDOWN_APP_VERSION = version;
    doCheck = false;
  };
in
craneLib.buildPackage (
  commonArgs
  // {
    # Upstream patches crates.io dependencies to local paths (gpui-fast, etc.).
    # Crane's buildDepsOnly stubs those paths, breaking crates such as
    # gpui-kit-assets, so build from the real source tree directly.
    cargoArtifacts = null;

    nativeBuildInputs = commonArgs.nativeBuildInputs ++ [
      autoPatchelfHook
      makeWrapper
      wrapGAppsHook3
    ];

    postInstall = ''
      install -Dm644 packaging/linux/com.fluxdown.app.desktop \
        "$out/share/applications/com.fluxdown.app.desktop"
      install -Dm644 assets/logo/fluxdown_logo.png \
        "$out/share/pixmaps/com.fluxdown.app.png"
      substituteInPlace "$out/share/applications/com.fluxdown.app.desktop" \
        --replace-fail 'Exec=fluxdown-desktop' "Exec=$out/bin/fluxdown-desktop"
    '';

    postFixup = ''
      for binary in ${lib.concatStringsSep " " binaries}; do
        patchelf "$out/bin/$binary" --add-rpath ${runtimePath}
        wrapProgram "$out/bin/$binary" \
          --prefix LD_LIBRARY_PATH : ${runtimePath} \
          --set-default XKB_CONFIG_ROOT "${xkeyboard_config}/share/X11/xkb"
      done
    '';

    meta = {
      description = "Native multi-protocol download manager";
      homepage = "https://github.com/zerx-lab/FluxDown";
      license = lib.licenses.agpl3Only;
      mainProgram = "fluxdown-desktop";
      platforms = [
        "x86_64-linux"
        "aarch64-linux"
      ];
    };
  }
)
