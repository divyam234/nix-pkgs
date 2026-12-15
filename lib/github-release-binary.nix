{
  stdenv,
  githubReleaseSource,
}:

{
  pname,
  release,
  repo,
  tagPrefix ? "v",
  binaryName ? pname,
  installName ? binaryName,
  nativeBuildInputs ? [ ],
  buildInputs ? [ ],
  postInstall ? "",
  sourceRoot ? ".",
  passthru ? { },
  meta ? { },
}:

let
  inherit (githubReleaseSource { inherit release repo tagPrefix; }) version sources src;
in
stdenv.mkDerivation {
  inherit pname version sourceRoot;

  inherit src;

  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;
  inherit nativeBuildInputs;
  inherit buildInputs;
  inherit passthru;

  installPhase = ''
    runHook preInstall

    install -Dm755 ${binaryName} "$out/bin/${installName}"
    ${postInstall}

    runHook postInstall
  '';

  meta = {
    mainProgram = installName;
    platforms = builtins.attrNames sources;
  }
  // meta;
}
