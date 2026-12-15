{ stdenv, fetchurl }:

{
  release,
  repo,
  tagPrefix ? "v",
}:

let
  metadata = builtins.fromJSON (builtins.readFile release);
  inherit (metadata) version sources;
  tag = metadata.releaseTag or "${tagPrefix}${version}";
  system = stdenv.hostPlatform.system;
  source = sources.${system} or (throw "${repo} is not packaged for ${system}");
in
{
  inherit version sources source;
  src = fetchurl {
    url = "https://github.com/${repo}/releases/download/${tag}/${source.asset}";
    inherit (source) hash;
  };
}
