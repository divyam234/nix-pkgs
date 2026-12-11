# nix-pkgs

Personal Nix flake for packages newer than nixpkgs.

## Use

```sh
nix run github:divyam234/nix-pkgs#rclone
nix profile install github:divyam234/nix-pkgs#rclone
```

Replace `rclone` with any package below.

## Packages

`aria2`, `brave`, `bun`, `codeforge`,
`fluxdown`, `foliate`, `hydra`, `iets`, `iets-classic`, `luciole`, `mcontrolcenter`, `nordvpn`, `opencode`, `pdfcraft`,
`rclone`, `restic`, `sonora`, `sublime`, `tern`, `hakone`, `zed-editor`, `zjstatus`.

`nix build .#all` excludes Hakone and Luciole to avoid lengthy source builds in CI.
Build them explicitly with `nix build .#hakone` or `nix build .#luciole`.

`iets-classic` provides `nix`, `nix-build`, `nix-shell`, `nix-instantiate`, and
`nix-eval-jobs` backed by iets, with fallback to nixpkgs' Nix for unsupported
commands. It is also available as `pkgs.iets-classic` through the overlay.
It is excluded from `all` to avoid command-name collisions.

```sh
nix build .#iets-classic
./result/bin/nix-instantiate --eval --expr '1 + 1'
```


## Rclone modules

NixOS and Home Manager rclone module documentation is in [modules/rclone/README.md](modules/rclone/README.md).

## Update

Luciole uses the upstream Nix package and Home Manager module, exposed as
`pkgs.luciole` through the overlay and `homeManagerModules.luciole`.
The scheduled package updater selects its latest stable GitHub release,
updates `inputs.luciole.url`, and refreshes the lock entry. Prereleases and
development commits are excluded. To update only Luciole manually:

```sh
uv run --with pyyaml --with semver==3.0.4 python scripts/update-releases.py updates.yml luciole
```

```sh
./scripts/update-all.sh
```

Updates flake inputs and package versions/hashes without bulk validation builds.
The scheduled package updater does the same. Rclone schema regeneration still
builds rclone when its version changes, keeping the module options in sync.
Validation remains opt-in:

```sh
./scripts/update-all.sh --check --build --smoke-test
```

`--build` builds changed packages, including VLC if it changed. To validate only
selected packages, invoke `scripts/update-releases.py` directly with their names.

NordVPN and rclone publishing workflows run daily. Manual runs support `force`
to rebuild existing releases; scheduled runs always use `force: false`.
