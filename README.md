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
`rclone`, `restic`, `sonora`, `sublime`, `tern`, `umbriel`, `hakone`, `zed-editor`, `zjstatus`.

`nix build .#all` excludes Hakone, Luciole and Umbriel to avoid lengthy source builds in CI.
Build them explicitly with `nix build .#hakone`, `nix build .#luciole` or `nix build .#umbriel`.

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

## Home Manager

Import `homeManagerModules.default` to load the Luciole, Umbriel and Rclone
modules and apply the default overlay automatically:

```nix
{
  imports = [ inputs.nix-pkgs.homeManagerModules.default ];
  programs.umbriel.enable = true;
  programs.umbriel.settings.layout.gap = 5;
}
```

Individual modules remain available. If using Home Manager with
`home-manager.useGlobalPkgs = true` on NixOS, configure the overlay at the
NixOS level and import the individual Home Manager modules instead.
For Umbriel NixOS session and portal integration, use `nixosModules.umbriel`.
## Add a package

Create `pkgs/<name>/default.nix`; the overlay and flake packages discover it
by directory name. Add `source.json` for pinned release data and an entry in
`updates.yml` only if automatic updates are desired.

Package definitions can request `githubReleaseSource`, `githubReleaseBinary`,
or `gpuiApp` as function arguments. The package registry supplies these helpers.
Use `githubReleaseSource` for shared source fetching with custom build steps,
`githubReleaseBinary` for simple executable archives, and `gpuiApp` for shared
GPUI runtime libraries. Keep alternate package names and platform-specific
exceptions explicit in `pkgs/default.nix`.

## Update

Package versions, asset names, and hashes are stored in `pkgs/<name>/source.json`.
Build instructions stay in `default.nix`. GitHub HEAD packages store their revision
and source hash instead of per-platform assets. `updates.yml` selects which
packages are updated automatically; manually pinned packages remain excluded.
Sublime retains its separate release metadata and updater.

Run the release metadata regression tests with:

```sh
uv run --with pyyaml --with semver==3.0.4 python -m unittest discover -s scripts/tests -v
```

Luciole and Umbriel use their upstream Nix packages and Home Manager modules,
exposed through the overlay and `homeManagerModules`.
The scheduled package updater selects their latest stable GitHub releases,
updates the corresponding input URLs, and refreshes their lock entries.
Prereleases and development commits are excluded. To update them manually:

```sh
uv run --with pyyaml --with semver==3.0.4 python scripts/update-releases.py updates.yml luciole umbriel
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
