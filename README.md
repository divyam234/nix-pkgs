# nix-pkgs

Personal Nix flake for packages newer than nixpkgs.

## Use

```sh
nix run github:divyam234/nix-pkgs#rclone
nix profile install github:divyam234/nix-pkgs#rclone
```

Replace `rclone` with any package below.

## Packages

`antigravity-cli` (`agy`), `aria2`, `brave`, `bun`, `codeforge`, `denial` (ARM64),
`hydra`, `luciole`, `mcontrolcenter`, `nordvpn`, `opencode`, `pdfcraft`,
`rclone`, `restic`, `sonora`, `sublime`, `tern`, `umbriel`, `zed-editor`, `zjstatus`.

`nix build .#all` excludes aria2, Luciole and Umbriel to avoid lengthy source builds in CI.
Build them explicitly with `nix build .#aria2`, `nix build .#luciole` or `nix build .#umbriel`.

`aria2` extends nixpkgs' source build with locally maintained
[Aria2-Pro-Core patches](pkgs/aria2/patches/README.md) and mimalloc.
The patches do not receive automatic tag updates.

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
Denial reads `denial.db` from its first-party ARM64 Arch repository, using the
published filenames and required engine ABI rather than Git tags or matching
shell/engine version numbers. Downloads must match the database's SHA-256 hashes;
GPG signatures are not verified. Shell and engine metadata update together,
including packaging-only revisions. The updater uses Python 3.14 (selected by
`.python-version`) for Zstandard repository databases.
Other Arch repositories can use `source: arch-repository`: set `repository` to
the architecture-specific repository URL, `database` to its database filename,
`package` to the package supplying the version, and `architecture` to the target
Arch architecture. Map output source keys to repository package names in `assets`.
Optional `compatibility` rules name a consumer asset, provider asset, and capability;
the provider must advertise the exact capability version required by the consumer.
Build instructions stay in `default.nix`. GitHub HEAD packages store their revision
and source hash instead of per-platform assets. `updates.yml` selects which
packages are updated automatically; manually pinned packages remain excluded.
Sublime is updated in-tree through the shared publisher workflow.

Run the release metadata regression tests with:

```sh
uv run --with pyyaml --with semver python -m unittest discover -s scripts/tests -v
```

Luciole and Umbriel use their upstream Nix packages and Home Manager modules,
exposed through the overlay and `homeManagerModules`.
The scheduled package updater selects their latest stable GitHub releases,
updates the corresponding input URLs, and refreshes their lock entries.
Prereleases and development commits are excluded. To update them manually:

```sh
uv run --with pyyaml --with semver python scripts/update-releases.py updates.yml luciole umbriel
```

To update flake inputs and package versions/hashes manually:

```sh
nix flake update
uv run --with pyyaml --with semver python scripts/update-releases.py updates.yml
```

The scheduled package updater does the same. Rclone schema regeneration still
builds rclone when its version changes, keeping the module options in sync.
Validation remains opt-in:

```sh
uv run --with pyyaml --with semver python scripts/update-releases.py \
  updates.yml --check --build --smoke-test
```

`--build` builds changed packages, including VLC if it changed. To validate only
selected packages, invoke `scripts/update-releases.py` directly with their names.

`publish.yml` drives all shared publishers (rclone, NordVPN, IDA Pro, and Sublime)
from the `publish:` schema in `updates.yml`. The scheduled workflow runs daily,
and manual runs support `package`, `version`, `build_only`, and `force` inputs. Scheduled runs always use `force: false`. Published releases are
verified before upload; `update.yml` updates their package pins like other
manifest packages, while Sublime's in-tree update is committed by `publish.yml`.
