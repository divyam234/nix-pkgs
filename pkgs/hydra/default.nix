{ githubReleaseBinary }:

githubReleaseBinary {
  pname = "hydra";
  repo = "divyam234/hydra";
  release = ./source.json;

  meta = {
    description = "Go-native HTTP/HTTPS download manager";
    homepage = "https://github.com/divyam234/hydra";
    maintainers = [ ];
  };
}
