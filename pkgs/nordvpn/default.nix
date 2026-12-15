{
  lib,
  stdenv,
  fetchurl,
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
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources;

  source =
    sources.${stdenv.hostPlatform.system}
      or (throw "nordvpn is not packaged for ${stdenv.hostPlatform.system}");
in
stdenv.mkDerivation {
  pname = "nordvpn";
  inherit version;

  src = fetchurl {
    url = "https://github.com/divyam234/nix-pkgs/releases/download/nordvpn-v${version}/${source.asset}";
    inherit (source) hash;
  };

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
