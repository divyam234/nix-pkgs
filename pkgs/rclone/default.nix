{
  lib,
  stdenv,
  fetchurl,
}:

let
  version = "1.76.1";

  sources = {
    x86_64-linux = {
      asset = "rclone-v1.76.1-linux-amd64.tar.gz";
      hash = "sha256-jVCeBwDNWhziEaLnaq0IJQaXD4brReFwdoUEQh8YCxo=";
      dir = "rclone-v${version}-linux-amd64";
    };

    aarch64-linux = {
      asset = "rclone-v1.76.1-linux-arm64.tar.gz";
      hash = "sha256-vMnfOScgUUljPpB0rM4+OoQBrWTIGGIE2oV673sWAdY=";
      dir = "rclone-v${version}-linux-arm64";
    };
  };

  source =
    sources.${stdenv.hostPlatform.system}
      or (throw "rclone is not packaged for ${stdenv.hostPlatform.system}");
in
stdenv.mkDerivation {
  pname = "rclone";
  inherit version;

  src = fetchurl {
    url = "https://github.com/divyam234/nix-pkgs/releases/download/rclone-v${version}/${source.asset}";
    inherit (source) hash;
  };

  sourceRoot = source.dir;

  dontConfigure = true;
  dontBuild = true;

  installPhase = ''
    runHook preInstall

    install -Dm755 rclone "$out/bin/rclone"
    install -Dm644 rclone.1 "$out/share/man/man1/rclone.1"

    runHook postInstall
  '';

  meta = {
    description = "Rclone fork from tgdrive";
    homepage = "https://github.com/tgdrive/rclone";
    license = lib.licenses.mit;
    maintainers = [ ];
    mainProgram = "rclone";
    platforms = builtins.attrNames sources;
  };
}
