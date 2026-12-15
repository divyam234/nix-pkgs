{
  lib,
  stdenv,
  githubReleaseSource,
  autoPatchelfHook,
  makeWrapper,
  copyDesktopItems,
  e2fsprogs,
  iproute2,
  libxslt,
  nftables,
  procps,
  systemdMinimal,
  wireguard-tools,
  openvpn,
}:
let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "divyam234/nix-pkgs";
      tagPrefix = "nordvpn-v";
    })
    version
    source
    src
    ;
in
stdenv.mkDerivation {
  pname = "nordvpn";
  inherit version;

  inherit src;

  sourceRoot = (lib.removeSuffix ".tar.gz" source.asset);

  nativeBuildInputs = [
    autoPatchelfHook
    makeWrapper
    copyDesktopItems
  ];

  buildInputs = [ ];

  dontConfigure = true;
  dontBuild = true;

  installPhase = ''
    runHook preInstall

    mkdir -p $out/bin $out/share

    # binaries from prebuilt tar
    install -Dm755 bin/nordvpn $out/bin/nordvpn
    install -Dm755 bin/nordvpnd $out/bin/nordvpnd
    install -Dm755 bin/norduserd $out/bin/norduserd 2>/dev/null || true

    # icons if present
    if [ -d share/icons ]; then
      cp -r share/icons $out/share/
    fi
    if [ -f assets/icon.svg ]; then
      install -Dm444 assets/icon.svg $out/share/icons/hicolor/scalable/apps/nordvpn.svg
    fi

    runHook postInstall
  '';

  postFixup = ''
    wrapProgram $out/bin/nordvpnd --prefix PATH : ${
      lib.makeBinPath [
        e2fsprogs
        iproute2
        libxslt
        nftables
        openvpn
        procps
        systemdMinimal
        wireguard-tools
      ]
    }
  '';

  meta = {
    description = "NordVPN command-line client and daemon for Linux (prebuilt)";
    homepage = "https://github.com/NordSecurity/nordvpn-linux";
    changelog = "https://github.com/NordSecurity/nordvpn-linux/releases/tag/${version}";
    license = lib.licenses.gpl3Only;
    maintainers = [ ];
    platforms = lib.platforms.linux;
    mainProgram = "nordvpn";
  };
}
