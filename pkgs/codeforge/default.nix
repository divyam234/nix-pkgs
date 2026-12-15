{ githubReleaseBinary }:

githubReleaseBinary {
  pname = "codeforge";
  repo = "divyam234/codeforge";
  release = ./source.json;

  meta = {
    description = "Model-neutral coding workspace runtime with MCP, OpenAPI, Git, file, plan, and process tools";
    homepage = "https://github.com/divyam234/codeforge";
    maintainers = [ ];
  };
}
