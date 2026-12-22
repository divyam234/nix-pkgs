{ githubReleaseBinary }:

githubReleaseBinary {
  pname = "gdl";
  repo = "divyam234/gdl";
  release = ./source.json;
  binaryName = "gdl";

  meta = {
    description = "Fast, lightweight Go download engine, library, and embedded Web UI";
    homepage = "https://github.com/divyam234/gdl";
    maintainers = [ ];
  };
}
