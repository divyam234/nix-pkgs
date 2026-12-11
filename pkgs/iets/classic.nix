{
  lib,
  runCommand,
  lndir,
  iets,
  nix,
}:

# Keep the real Nix available for commands iets does not implement.
runCommand "iets-classic-${iets.version}"
  {
    passthru = {
      inherit (nix) pname version;
    };
    meta = {
      description = "Nix commands backed by iets with fallback to Nix";
      homepage = "https://github.com/numtide/iets";
      inherit (iets.meta) license platforms;
      mainProgram = "nix";
    };
  }
  ''
    mkdir -p "$out/bin" "$out/share/iets"
    for o in ${toString (map (o: nix.${o}) (lib.intersectLists [ "out" "man" "doc" ] nix.outputs))}; do
      ${lndir}/bin/lndir -silent "$o" "$out"
    done
    # Preserve absolute links: relative links to nix would reach iets.
    for f in ${nix}/bin/*; do
      ln -sf "$f" "$out/bin/"
    done
    echo -n "${nix}/bin" > "$out/share/iets/real-nix-bin"
    for n in nix-instantiate nix-build nix-eval-jobs nix-shell nix; do
      ln -sf ${iets}/bin/iets "$out/bin/$n"
    done
  ''
