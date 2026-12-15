{
  githubReleaseBinary,
}:

let
  inherit (builtins.fromJSON (builtins.readFile ./source.json)) version sources;
in
githubReleaseBinary {
  inherit version sources;
  pname = "codeforge";
  owner = "divyam234";
  repo = "codeforge";

  binaryName = "codeforge";

  meta = {
    description = "Model-neutral coding workspace runtime with MCP, OpenAPI, Git, file, plan, and process tools";
    homepage = "https://github.com/divyam234/codeforge";
    maintainers = [ ];
  };
}
