{
  lib,
  stdenv,
  githubReleaseSource,
  bzip2,
  makeBinaryWrapper,
  installShellFiles,
  openssh,
  rclone,
}:

let
  inherit
    (githubReleaseSource {
      release = ./source.json;
      repo = "restic/restic";
    })
    version
    sources
    src
    ;
in
stdenv.mkDerivation {
  pname = "restic";
  inherit version;

  inherit src;

  nativeBuildInputs = [
    bzip2
    makeBinaryWrapper
    installShellFiles
  ];

  dontConfigure = true;
  dontBuild = true;
  dontStrip = true;

  unpackPhase = ''
    runHook preUnpack
    bunzip2 --stdout "$src" > restic
    runHook postUnpack
  '';

  installPhase = ''
    runHook preInstall
    install -Dm755 restic "$out/bin/restic"
    runHook postInstall
  '';

  postInstall = ''
    wrapProgram $out/bin/restic \
      --prefix PATH : "${
        lib.makeBinPath [
          openssh
          rclone
        ]
      }"
  ''
  + lib.optionalString (stdenv.hostPlatform == stdenv.buildPlatform) ''
    $out/bin/restic generate \
      --bash-completion restic.bash \
      --fish-completion restic.fish \
      --zsh-completion restic.zsh \
      --man .
    installShellCompletion restic.{bash,fish,zsh}
    installManPage *.1
  '';

  meta = {
    description = "Backup program that is fast, efficient and secure";
    homepage = "https://restic.net";
    changelog = "https://github.com/restic/restic/blob/v${version}/CHANGELOG.md";
    license = lib.licenses.bsd2;
    mainProgram = "restic";
    platforms = builtins.attrNames sources;
    maintainers = [ ];
  };
}
