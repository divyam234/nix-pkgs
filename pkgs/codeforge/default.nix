{
  githubReleaseBinary,
}:

let
  version = "0.6.8";

  sources = {
    x86_64-linux = {
      asset = "codeforge_0.6.8_linux_amd64.tar.gz";
      hash = "sha256-jvP4zumV8MZrJmipM0HVbVtRwtt4HbYxUnZM0I3Qzfo=";
    };

    aarch64-linux = {
      asset = "codeforge_0.6.8_linux_arm64.tar.gz";
      hash = "sha256-EkTSnSYFqbRVKjWmmLSilhSUdAlNkzhtMaQhmXpEriE=";
    };
  };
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
