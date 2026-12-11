{
  lib,
  stdenvNoCC,
  fetchurl,
}:

let
  version = "0.4.1";

  sources = {
    x86_64-linux = {
      asset = "iets-${version}-x86_64-linux";
      hash = "sha256-x+r/clD8dhpuhtvICJ8ubZpfyYyVhbNinZtNGG0n8ww=";
    };
    aarch64-linux = {
      asset = "iets-${version}-aarch64-linux";
      hash = "sha256-GDkvF0+UUuCF2wb8gNpSK0yzy0EpzdoJwJtEcJg6e6o=";
    };
  };

  source =
    sources.${stdenvNoCC.hostPlatform.system}
      or (throw "iets is not packaged for ${stdenvNoCC.hostPlatform.system}");
in
stdenvNoCC.mkDerivation {
  pname = "iets";
  inherit version;

  src = fetchurl {
    url = "https://github.com/numtide/iets/releases/download/v${version}/${source.asset}";
    inherit (source) hash;
  };

  dontUnpack = true;
  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;

  installPhase = ''
    runHook preInstall

    install -Dm755 "$src" "$out/bin/iets"

    runHook postInstall
  '';

  meta = {
    description = "Nix client reimplemented in Rust";
    homepage = "https://github.com/numtide/iets";
    license = lib.licenses.lgpl21Plus;
    mainProgram = "iets";
    platforms = builtins.attrNames sources;
  };
}
