{
  buildGoModule,
  copyDesktopItems,
  e2fsprogs,
  fetchgit,
  iproute2,
  lib,
  libxslt,
  makeDesktopItem,
  makeWrapper,
  nftables,
  openvpn,
  procps,
  systemdMinimal,
  wireguard-tools,
  source ? builtins.fromJSON (builtins.readFile ./source.json),
}:

buildGoModule (finalAttrs: {
  pname = "nordvpn";
  inherit (source) version vendorHash;

  src = fetchgit {
    inherit (source) url rev hash;
  };

  nativeBuildInputs = [
    copyDesktopItems
    makeWrapper
  ];

  preBuild = ''
    # Point NorduserdBinaryPath at the installed helper.
    substituteInPlace internal/constants.go \
      --replace-fail "/usr/lib/nordvpn" "$out/bin"

    # Use the packaged OpenVPN executable rather than looking in $out/bin.
    substituteInPlace daemon/vpn/openvpn/config.go \
      --replace-fail 'filepath.Join(internal.AppDataPathStatic, "openvpn")' \
        '"${openvpn}/bin/openvpn"'
  '';

  ldflags = [
    "-X main.Environment=prod"
    "-X main.Version=${finalAttrs.version}"
  ];

  subPackages = [
    "cmd/cli"
    "cmd/daemon"
    "cmd/norduser"
  ];

  checkPhase = ''
    runHook preCheck

    go test ./cli
    # Skip tests that require network access.
    go test ./daemon -skip \
      'TestTransports|TestH1Transport_RoundTrip|Test.*FileList_RealURL'
    go test ./norduser

    runHook postCheck
  '';

  postInstall = ''
    mv "$out/bin/cli" "$out/bin/nordvpn"
    mv "$out/bin/daemon" "$out/bin/nordvpnd"
    mv "$out/bin/norduser" "$out/bin/norduserd"

    icons="$out/share/icons/hicolor/scalable/apps"
    install -Dm444 assets/icon.svg "$icons/nordvpn.svg"
    for file in assets/tray-*.svg; do
      install -m444 "$file" "$icons/nordvpn-$(basename "$file")"
    done
  '';

  postFixup = ''
    wrapProgram "$out/bin/nordvpnd" --prefix PATH : ${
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

  desktopItems = [
    (makeDesktopItem {
      comment = "Handles NordVPN OAuth browser login callbacks.";
      desktopName = "NordVPN CLI";
      exec = "nordvpn click %u";
      mimeTypes = [ "x-scheme-handler/nordvpn" ];
      name = "nordvpn";
      noDisplay = true;
      terminal = true;
    })
  ];

  meta = {
    description = "NordVPN command-line client and daemon for Linux";
    homepage = "https://github.com/NordSecurity/nordvpn-linux";
    changelog = "https://github.com/NordSecurity/nordvpn-linux/releases/tag/${finalAttrs.version}";
    license = lib.licenses.gpl3Only;
    platforms = lib.platforms.linux;
    mainProgram = "nordvpn";
  };
})
