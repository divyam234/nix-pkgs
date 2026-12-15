{
  githubReleaseBinary,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources;
in
githubReleaseBinary {
  inherit version sources;
  pname = "hydra";
  owner = "divyam234";
  repo = "hydra";

  binaryName = "hydra";

  meta = {
    description = "Go-native HTTP/HTTPS download manager";
    homepage = "https://github.com/divyam234/hydra";
    maintainers = [ ];
  };
}
