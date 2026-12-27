#!/usr/bin/env python3
import argparse
import base64
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import semver
import yaml


REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class PackageUpdate:
    name: str
    file: Path
    old_version: str
    new_version: str
    tag: str
    sources: dict
    changed: bool
    text: str


def run_json(command):
    try:
        result = subprocess.run(
            command,
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
    except subprocess.CalledProcessError as error:
        message = error.stderr.strip() or error.stdout.strip() or str(error)
        raise RuntimeError(f"command failed: {' '.join(command)}\n{message}") from error

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            f"command returned invalid JSON: {' '.join(command)}"
        ) from error


def run_command(command, *, capture=False):
    try:
        return subprocess.run(
            command,
            check=True,
            cwd=REPO_ROOT,
            text=True,
            stdout=subprocess.PIPE if capture else None,
            stderr=subprocess.PIPE if capture else None,
        )
    except subprocess.CalledProcessError as error:
        message = ""
        if capture:
            message = error.stderr.strip() or error.stdout.strip()
        suffix = f"\n{message}" if message else ""
        raise RuntimeError(f"command failed: {' '.join(command)}{suffix}") from error


def run_gh_releases(repo):
    pages = run_json(
        [
            "gh",
            "api",
            "--paginate",
            "--slurp",
            f"repos/{repo}/releases?per_page=100",
        ]
    )
    return [release for page in pages for release in page]


def run_gh_release_assets(repo, release_id):
    return run_json(
        ["gh", "api", f"repos/{repo}/releases/{release_id}/assets?per_page=100"]
    )


def load_release_assets(release, config):
    asset_specs = config.get("assets", {})
    if not asset_specs or release.get("assets") or all(
        isinstance(spec, dict) and "url" in spec for spec in asset_specs.values()
    ):
        return release
    release = dict(release)
    release["assets"] = run_gh_release_assets(config["repo"], release["id"])
    return release


def run_gh_latest_release(repo):
    return run_json(["gh", "api", f"repos/{repo}/releases/latest"])


def run_gh_selected_releases(config):
    release_cfg = config.get("release", {})
    source = release_cfg.get("source", "latest")

    if source == "latest":
        return [run_gh_latest_release(config["repo"])]
    if source == "list":
        return run_gh_releases(config["repo"])

    raise RuntimeError(f"unknown release source: {source}")


def run_gh_commit(repo, ref):
    return run_json(["gh", "api", f"repos/{repo}/commits/{ref}"])


def run_npm_latest(package):
    url = f"https://registry.npmjs.org/{package}/latest"
    request = urllib.request.Request(url, headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            data = json.load(response)
    except Exception as error:
        raise RuntimeError(
            f"could not fetch npm metadata for {package}: {error}"
        ) from error
    if not isinstance(data, dict) or "version" not in data:
        raise RuntimeError(f"npm metadata for {package} has no version field")
    return data


def prefetch_hash(url):
    # Archive names can contain Arch epoch separators, which Nix store names reject.
    return run_json(
        ["nix", "store", "prefetch-file", "--json", "--name", "source", url]
    )["hash"]


def prefetch_github_source(repo, rev, *, fetch_submodules=False):
    owner, repo_name = repo.split("/", 1)
    expr = f'''
let
  flake = builtins.getFlake "path:{REPO_ROOT}";
  pkgs = import flake.inputs.nixpkgs {{ system = builtins.currentSystem; }};
in
pkgs.fetchFromGitHub {{
  owner = "{owner}";
  repo = "{repo_name}";
  rev = "{rev}";
  hash = pkgs.lib.fakeHash;
  fetchSubmodules = {str(fetch_submodules).lower()};
}}
'''
    return prefetch_nix_hash(expr, f"source for {repo}@{rev}")


def prefetch_nix_hash(expr, description):
    with tempfile.NamedTemporaryFile("w", suffix=".nix") as file:
        file.write(expr)
        file.flush()
        result = subprocess.run(
            ["nix", "build", "--no-link", "--impure", "--file", file.name],
            cwd=REPO_ROOT,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    output = f"{result.stdout}\n{result.stderr}"
    match = re.search(r"got:\s+(sha256-[A-Za-z0-9+/=]+)", output)
    if not match:
        raise RuntimeError(
            f"could not prefetch hash for {description}\n{output.strip()}"
        )
    return match.group(1)


def load_manifest(path):
    with path.open() as file:
        data = yaml.safe_load(file)
    if not isinstance(data, dict) or not isinstance(data.get("packages"), dict):
        raise RuntimeError("manifest must contain top-level `packages` mapping")
    return data["packages"]


def render_metadata(metadata):
    return json.dumps(metadata, indent=2) + "\n"


def github_head_version(current, commit, config):
    version_cfg = config.get("version", {})
    base = version_cfg.get("base") or current.split("-unstable-", 1)[0]
    if not version_cfg.get("dateSuffix", True):
        return base
    date = commit["commit"]["committer"]["date"][:10]
    return f"{base}-unstable-{date}"


def resolve_asset_name(assets_index, asset_spec, version):
    if isinstance(asset_spec, str):
        asset_spec = {"name": asset_spec}

    if not isinstance(asset_spec, dict):
        raise RuntimeError(
            "asset spec must be a string or an object with 'name' or 'pattern'"
        )

    if "name" in asset_spec:
        name = asset_spec["name"].format(version=version)
        if name not in assets_index:
            raise RuntimeError(f"release has no asset named {name}")
        return name

    pattern = asset_spec.get("pattern")
    if not pattern:
        raise RuntimeError("asset spec must contain 'name' or 'pattern'")

    regex = re.compile(pattern.format(version=re.escape(version)))
    matches = sorted(name for name in assets_index if regex.search(name))
    if not matches:
        raise RuntimeError(f"release has no asset matching pattern: {pattern}")
    if len(matches) != 1:
        raise RuntimeError(
            f"release has multiple assets matching pattern {pattern}: {', '.join(matches)}"
        )
    return matches[0]


def release_has_configured_assets(release, config):
    asset_specs = config.get("assets")
    if not asset_specs:
        return True

    version = release_version(release, config)
    assets_index = {asset["name"]: asset for asset in release.get("assets", [])}
    for asset_spec in asset_specs.values():
        if isinstance(asset_spec, dict) and "url" in asset_spec:
            continue
        try:
            resolve_asset_name(assets_index, asset_spec, version)
        except RuntimeError as error:
            if "multiple assets" in str(error):
                raise
            return False
    return True


def release_version(release, config):
    version_cfg = config.get("version", {})
    source = version_cfg.get("source", "tag")

    if source == "tag":
        return release["tag_name"].removeprefix(config.get("tagPrefix", "v"))

    if source == "release-name-date":
        prefix = version_cfg.get("prefix", "")
        match = re.search(r"\d{4}-\d{2}-\d{2}", release.get("name", ""))
        if not match:
            raise RuntimeError("could not find YYYY-MM-DD date in release name")
        return f"{prefix}{match.group(0)}"

    if source == "release-name":
        pattern = version_cfg.get("pattern")
        if not pattern:
            raise RuntimeError("release-name version source requires a pattern")
        match = re.search(pattern, release.get("name", ""))
        if not match:
            raise RuntimeError(f"release name did not match version pattern: {pattern}")
        return match.group(1)

    raise RuntimeError(f"unknown version source: {source}")


def parse_semver(version):
    try:
        return semver.Version.parse(version)
    except ValueError:
        return None


def select_release(releases, config):
    release_cfg = config.get("release", {})
    include_drafts = release_cfg.get("includeDrafts", False)
    include_prereleases = release_cfg.get("includePrereleases", False)
    sort_by = release_cfg.get("sortBy", "semver")
    tag_pattern = release_cfg.get("tagPattern")
    tag_regex = re.compile(tag_pattern) if tag_pattern else None

    candidates = []
    for release in releases:
        if release.get("draft") and not include_drafts:
            continue
        if release.get("prerelease") and not include_prereleases:
            continue
        if tag_regex and not tag_regex.fullmatch(release.get("tag_name", "")):
            continue
        if config.get("version", {}).get("requireSemver") and not parse_semver(
            release_version(release, config)
        ):
            continue
        release = load_release_assets(release, config)
        if not release_has_configured_assets(release, config):
            continue
        candidates.append(release)

    if not candidates:
        raise RuntimeError(
            "no release matched the configured release policy and assets"
        )

    if sort_by == "publishedAt":
        return max(
            candidates,
            key=lambda release: (
                release.get("published_at") or release.get("created_at") or ""
            ),
        )
    if sort_by != "semver":
        raise RuntimeError(f"unknown release sort order: {sort_by}")

    versioned = []
    for release in candidates:
        version = release_version(release, config)
        parsed = parse_semver(version)
        if parsed is not None:
            versioned.append((parsed, release))

    if versioned:
        return max(versioned, key=lambda item: item[0])[1]

    return max(
        candidates,
        key=lambda release: (
            release.get("published_at") or release.get("created_at") or ""
        ),
    )


def prepare_npm_update(repo_root, package_name, config):
    package = config.get("package")
    if not package:
        raise RuntimeError("npm source requires a `package` field")
    if not config.get("assets"):
        raise RuntimeError("npm source requires an `assets` mapping")

    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    metadata = json.loads(package_text)
    old_version = metadata["version"]

    new_version = run_npm_latest(package)["version"]
    tag = f"{package}@{new_version}"

    old_semver = parse_semver(old_version)
    new_semver = parse_semver(new_version)
    if old_semver and new_semver and new_semver < old_semver:
        raise RuntimeError(
            f"refusing to downgrade {package_name} from {old_version} to {new_version}"
        )

    updates = {}
    for system, asset_spec in config["assets"].items():
        if not isinstance(asset_spec, dict) or "url" not in asset_spec:
            raise RuntimeError(
                f"npm source only supports direct `url` assets ({system})"
            )
        asset_url = asset_spec["url"].format(version=new_version)
        asset_name = asset_url.rsplit("/", 1)[-1]
        updates[system] = {
            "asset": asset_name,
            "hash": prefetch_hash(asset_url),
            "url": asset_url,
        }

    metadata.update(
        version=new_version,
        sources={
            system: {"asset": source["asset"], "hash": source["hash"]}
            for system, source in updates.items()
        },
    )
    updated_text = render_metadata(metadata)

    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=new_version,
        tag=tag,
        sources=updates,
        changed=updated_text != package_text,
        text=updated_text,
    )


def prepare_update(repo_root, package_name, config):
    if config.get("source") == "arch-repository":
        return prepare_arch_repository_update(repo_root, package_name, config)

    if config.get("source") == "stencil":
        return prepare_stencil_update(repo_root, package_name, config)

    if config.get("source") == "github-release-flake":
        return prepare_github_release_flake_update(repo_root, package_name, config)

    if config.get("source") == "github-head":
        return prepare_github_head_update(repo_root, package_name, config)

    if config.get("source") == "git-tag":
        return prepare_git_tag_update(repo_root, package_name, config)

    if config.get("source") == "npm":
        return prepare_npm_update(repo_root, package_name, config)

    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    metadata = json.loads(package_text)
    old_version = metadata["version"]

    release = select_release(run_gh_selected_releases(config), config)
    tag = release["tag_name"]
    new_version = release_version(release, config)

    old_semver = parse_semver(old_version)
    new_semver = parse_semver(new_version)
    sort_by = config.get("release", {}).get("sortBy", "semver")
    if sort_by == "semver" and old_semver and new_semver and new_semver < old_semver:
        raise RuntimeError(
            f"refusing to downgrade {package_name} from {old_version} to {new_version}"
        )

    release_assets = {asset["name"]: asset for asset in release.get("assets", [])}
    updates = {}
    used_assets = set()

    for system, asset_spec in config["assets"].items():
        if isinstance(asset_spec, dict) and "url" in asset_spec:
            asset_url = asset_spec["url"].format(version=new_version)
            asset_name = asset_url.rsplit("/", 1)[-1]
            updates[system] = {
                "asset": asset_name,
                "hash": prefetch_hash(asset_url),
                "url": asset_url,
            }
            continue
        asset_name = resolve_asset_name(release_assets, asset_spec, new_version)
        if asset_name in used_assets and not config.get("allowSharedAsset", False):
            raise RuntimeError(
                f"asset {asset_name} was selected for more than one platform"
            )
        used_assets.add(asset_name)
        asset_url = release_assets[asset_name].get(
            "browser_download_url"
        ) or release_assets[asset_name].get("url")
        if not asset_url:
            raise RuntimeError(f"release asset {asset_name} has no download URL")
        updates[system] = {
            "asset": asset_name,
            "hash": prefetch_hash(asset_url),
        }

    metadata.update(version=new_version, sources=updates)
    if config.get("downloadTagField"):
        metadata[config["downloadTagField"]] = tag
    updated_text = render_metadata(metadata)

    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=new_version,
        tag=tag,
        sources=updates,
        changed=updated_text != package_text,
        text=updated_text,
    )


def parse_arch_database(data):
    packages = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as archive:
        for member in archive:
            if not member.isfile() or not member.name.endswith("/desc"):
                continue
            fields = {}
            field = None
            for line in archive.extractfile(member).read().decode().splitlines():
                if line.startswith("%") and line.endswith("%"):
                    field = line.strip("%")
                    fields[field] = []
                elif line and field:
                    fields[field].append(line)
            name = arch_field(fields, "NAME")
            if name in packages:
                raise RuntimeError(f"duplicate repository package: {name}")
            packages[name] = fields
    return packages


def arch_field(package, field):
    values = package.get(field, [])
    if len(values) != 1:
        raise RuntimeError(f"expected one repository {field} field")
    return values[0]


def fetch_arch_database(url):
    # The repository rejects urllib's default user agent.
    request = urllib.request.Request(
        url, headers={"User-Agent": "nix-pkgs-updater/1.0"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return parse_arch_database(response.read())
    except Exception as error:
        raise RuntimeError(f"could not read repository database {url}: {error}") from error


def prepare_arch_repository_update(repo_root, package_name, config):
    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    metadata = json.loads(package_text)
    base = config["repository"].rstrip("/")
    packages = fetch_arch_database(f"{base}/{config['database']}")
    assets = config["assets"]
    for name in {config["package"], *assets.values()}:
        if name not in packages:
            raise RuntimeError(f"repository has no {name} package")
    for rule in config.get("compatibility", []):
        consumer = packages[assets[rule["consumer"]]]
        provider = packages[assets[rule["provider"]]]
        capability = rule["capability"]
        requirements = [
            dep
            for dep in consumer.get("DEPENDS", [])
            if dep.startswith(f"{capability}=")
        ]
        if len(requirements) != 1 or requirements[0] not in provider.get("PROVIDES", []):
            raise RuntimeError(
                f"{rule['provider']} does not provide {rule['consumer']}'s "
                f"required capability {capability}"
            )

    # Keep upstream pkgver for runtime smoke tests. Exact epoch/pkgrel and
    # independent package revisions remain recorded in each published filename.
    primary = packages[config["package"]]
    version = arch_field(primary, "VERSION").split(":", 1)[-1].rsplit("-", 1)[0]
    old_version = metadata["version"]
    old_semver, new_semver = parse_semver(old_version), parse_semver(version)
    if old_semver and new_semver and new_semver < old_semver:
        raise RuntimeError(
            f"refusing to downgrade {package_name} from {old_version} to {version}"
        )
    sources = {}
    for role, name in assets.items():
        package = packages[name]
        if arch_field(package, "ARCH") not in (config["architecture"], "any"):
            raise RuntimeError(f"wrong repository architecture for {role}")
        filename = arch_field(package, "FILENAME")
        if not re.fullmatch(r"[A-Za-z0-9._+:\-]+", filename):
            raise RuntimeError(f"invalid repository filename: {filename}")
        checksum = arch_field(package, "SHA256SUM")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
            raise RuntimeError(f"invalid repository SHA256SUM for {role}")
        expected = "sha256-" + base64.b64encode(bytes.fromhex(checksum)).decode()
        url = f"{base}/{filename}"
        actual = prefetch_hash(url)
        if actual != expected:
            raise RuntimeError(f"repository checksum mismatch for {filename}")
        sources[role] = {"asset": filename, "hash": actual, "url": url}
    metadata.update(version=version, sources=sources)
    text = render_metadata(metadata)
    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=version,
        tag=arch_field(primary, "VERSION"),
        sources=sources,
        changed=text != package_text,
        text=text,
    )

def fetch_stencil_latest(url):
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": "nix-pkgs-updater/1.0",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except Exception as error:
        raise RuntimeError(f"could not read Stencil release metadata {url}: {error}") from error


def prepare_stencil_update(repo_root, package_name, config):
    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    metadata = json.loads(package_text)
    old_version = metadata["version"]

    base = config.get("url", "https://build.stencil.so").rstrip("/")
    product = config["product"]
    channel = config.get("channel", "stable")
    targets = config["targets"]

    version = None
    sources = {}
    for system, target in targets.items():
        api_url = f"{base}/api/products/{product}/latest/{target}?channel={channel}"
        data = fetch_stencil_latest(api_url)
        build = data.get("build") or {}
        file_info = data.get("file") or {}
        download = str(data.get("download") or "")

        build_version = str(build.get("version") or "")
        if not build_version or build.get("channel") != channel:
            raise RuntimeError(f"unexpected Stencil release metadata for {target}")
        if version is None:
            version = build_version
        elif build_version != version:
            raise RuntimeError(
                f"Stencil version mismatch across targets: {version} vs {build_version}"
            )

        asset_name = str(file_info.get("name") or "")
        if not re.fullmatch(r"[A-Za-z0-9._+-]+", asset_name):
            raise RuntimeError(f"invalid Stencil asset name for {target}: {asset_name}")
        checksum = str(file_info.get("sha256") or "")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", checksum):
            raise RuntimeError(f"invalid Stencil SHA-256 for {target}")
        if not download.startswith("https://"):
            raise RuntimeError(f"expected HTTPS download URL for {target}")

        expected = "sha256-" + base64.b64encode(bytes.fromhex(checksum)).decode()
        actual = prefetch_hash(download)
        if actual != expected:
            raise RuntimeError(f"Stencil checksum mismatch for {asset_name}")
        sources[system] = {"asset": asset_name, "hash": actual, "url": download}

    old_semver, new_semver = parse_semver(old_version), parse_semver(version)
    if old_semver and new_semver and new_semver < old_semver:
        raise RuntimeError(
            f"refusing to downgrade {package_name} from {old_version} to {version}"
        )

    metadata.update(version=version, sources=sources)
    text = render_metadata(metadata)
    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=version,
        tag=f"v{version}",
        sources=sources,
        changed=text != package_text,
        text=text,
    )

def flake_release_pattern(input_name, repo):
    return re.compile(
        rf'(\b{re.escape(input_name)}\s*=\s*\{{\s*url\s*=\s*"github:{re.escape(repo)}/)([^"]+)(";)'
    )


def prepare_github_release_flake_update(repo_root, package_name, config):
    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    pattern = flake_release_pattern(config["input"], config["repo"])
    matches = list(pattern.finditer(package_text))
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one release URL for input {config['input']}"
        )
    old_tag = matches[0].group(2)
    old_version = release_version({"tag_name": old_tag}, config)
    release = select_release(run_gh_selected_releases(config), config)
    tag = release["tag_name"]
    new_version = release_version(release, config)
    old_semver, new_semver = parse_semver(old_version), parse_semver(new_version)
    if old_semver and new_semver and new_semver < old_semver:
        raise RuntimeError(
            f"refusing to downgrade {package_name} from {old_version} to {new_version}"
        )
    if not re.fullmatch(r"[A-Za-z0-9._+-]+", tag):
        raise RuntimeError(f"unsupported release tag: {tag}")
    updated_text = pattern.sub(
        lambda match: match.group(1) + tag + match.group(3), package_text
    )
    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=new_version,
        tag=tag,
        sources={
            "flake": {
                "input": config["input"],
                "repo": config["repo"],
            }
        },
        changed=updated_text != package_text,
        text=updated_text,
    )


def latest_git_tag(url, prefix):
    output = run_command(
        ["git", "ls-remote", "--tags", "--", url], capture=True
    ).stdout
    tags = {}
    for line in output.splitlines():
        rev, ref = line.split("\t", 1)
        tags[ref] = rev
    candidates = []
    for ref, rev in tags.items():
        name = ref.removeprefix("refs/tags/")
        if not name.startswith(prefix):
            continue
        version = parse_semver(name.removeprefix(prefix))
        if version and not version.prerelease and not version.build:
            candidates.append((version, name, tags.get(ref + "^{}", rev)))
    if not candidates:
        raise RuntimeError(f"no stable version tag found in {url}")
    version, tag, rev = max(candidates)
    return str(version), tag, rev


def prefetch_git_package_hash(package_name, source, field, output):
    expr = f'''
let
  flake = builtins.getFlake {json.dumps(f"path:{REPO_ROOT}")};
  pkg = flake.packages.${{builtins.currentSystem}}.{json.dumps(package_name)};
  source = builtins.fromJSON {json.dumps(json.dumps(source))};
in
(pkg.override {{
  source = source // {{ {field} = flake.inputs.nixpkgs.lib.fakeHash; }};
}}).{output}
'''
    return prefetch_nix_hash(expr, f"{package_name} {output} at {source['rev']}")


def prepare_git_tag_update(repo_root, package_name, config):
    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    metadata = json.loads(package_text)
    old_version, old_rev = metadata["version"], metadata["rev"]
    version, tag, rev = latest_git_tag(metadata["url"], config.get("tagPrefix", ""))
    if semver.Version.parse(version) < semver.Version.parse(old_version):
        raise RuntimeError(
            f"refusing to downgrade {package_name} from {old_version} to {version}"
        )

    metadata.update(version=version, rev=rev)
    if rev != old_rev:
        metadata["hash"] = prefetch_git_package_hash(
            package_name, metadata, "hash", "src"
        )
        if "vendorHash" in metadata:
            metadata["vendorHash"] = prefetch_git_package_hash(
                package_name, metadata, "vendorHash", "goModules"
            )
    updated_text = render_metadata(metadata)
    source = {"oldRev": old_rev, "rev": rev, "hash": metadata["hash"]}
    if "vendorHash" in metadata:
        source["vendorHash"] = metadata["vendorHash"]
    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=version,
        tag=tag,
        sources={"source": source},
        changed=updated_text != package_text,
        text=updated_text,
    )


def prepare_github_head_update(repo_root, package_name, config):
    package_file = repo_root / config["file"]
    package_text = package_file.read_text()
    metadata = json.loads(package_text)
    old_version = metadata["version"]
    old_rev = metadata["rev"]

    ref = config.get("ref", "HEAD")
    commit = run_gh_commit(config["repo"], ref)
    rev = commit["sha"]
    new_version = github_head_version(old_version, commit, config)
    fetch_submodules = config.get("fetchSubmodules", False)
    if config.get("archive"):
        # The package fetches a tar archive (fetchurl), so hash the archive
        # itself with the same prefetch used for release assets.
        source_hash = prefetch_hash(
            f"https://github.com/{config['repo']}/archive/{rev}.tar.gz"
        )
    else:
        source_hash = prefetch_github_source(
            config["repo"],
            rev,
            fetch_submodules=fetch_submodules,
        )

    metadata.update(version=new_version, rev=rev, hash=source_hash)
    updated_text = render_metadata(metadata)

    return PackageUpdate(
        name=package_name,
        file=package_file,
        old_version=old_version,
        new_version=new_version,
        tag=rev,
        sources={
            "source": {
                "oldRev": old_rev,
                "rev": rev,
                "hash": source_hash,
            }
        },
        changed=updated_text != package_text,
        text=updated_text,
    )


def verify_update(update):
    current_text = update.file.read_text()
    problems = []
    if update.file.suffix == ".json":
        if json.loads(current_text) != json.loads(update.text):
            problems.append("release metadata does not match the selected release")
        return problems
    if "flake" in update.sources:
        source = update.sources["flake"]
        match = flake_release_pattern(source["input"], source["repo"]).search(
            current_text
        )
        if match is None or match.group(2) != update.tag:
            problems.append(f"flake input release tag does not match {update.tag}")
        return problems
    raise RuntimeError(f"unsupported metadata file: {update.file}")


def run_smoke_test(package_name, config, version):
    test = config.get("test")
    if not test:
        return None

    command = test.get("command") or f"bin/{package_name}"
    args = [str(arg).format(version=version) for arg in test.get("args", ["--version"])]
    executable = REPO_ROOT / "result" / command
    result = run_command([str(executable), *args], capture=True)
    output = f"{result.stdout}\n{result.stderr}".strip()
    expected = test.get("expectedOutput")
    if expected and expected.format(version=version) not in output:
        raise RuntimeError(
            f"smoke test for {package_name} did not contain expected output: "
            f"{expected.format(version=version)!r}"
        )
    return output


def prepare_named_update(repo_root, package_configs, name):
    try:
        return prepare_update(repo_root, name, package_configs[name])
    except RuntimeError as error:
        raise RuntimeError(f"{name}: {error}") from error


def render_report(updates, validation):
    lines = ["# Automated package update", ""]
    changed = [update for update in updates if update.changed]
    if not changed:
        lines.extend(["No package updates were found.", ""])
    for update in changed:
        if "flake" in update.sources:
            lines.extend(
                [
                    f"## {update.name}: {update.old_version} → {update.new_version}",
                    "",
                    f"Flake input: `{update.sources['flake']['input']}`",
                    f"Release tag: `{update.tag}`",
                    "",
                ]
            )
            continue
        if "source" in update.sources:
            source = update.sources["source"]
            lines.extend(
                [
                    f"## {update.name}: {update.old_version} → {update.new_version}",
                    "",
                    f"Source revision: `{source['oldRev']}` → `{source['rev']}`",
                    "",
                    f"Source hash: `{source['hash']}`",
                    "",
                ]
            )
            continue

        lines.extend(
            [
                f"## {update.name}: {update.old_version} → {update.new_version}",
                "",
                f"Release tag: `{update.tag}`",
                "",
                "| Platform | Asset | Hash |",
                "| --- | --- | --- |",
            ]
        )
        for system, source in update.sources.items():
            lines.append(f"| `{system}` | `{source['asset']}` | `{source['hash']}` |")
        lines.append("")

    if validation:
        lines.extend(["## Validation", ""])
        lines.extend(f"- {item}" for item in validation)
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(
        description="Update package versions/hashes from GitHub releases"
    )
    parser.add_argument("manifest", nargs="?", default="updates.yml", type=Path)
    parser.add_argument("packages", nargs="*", help="Optional package names to update")
    parser.add_argument(
        "--dry-run", action="store_true", help="Resolve updates without editing files"
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify current files against selected releases",
    )
    parser.add_argument(
        "--check", action="store_true", help="Run `nix flake check` after updating"
    )
    parser.add_argument(
        "--build", action="store_true", help="Build each changed package"
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run configured smoke tests after builds",
    )
    parser.add_argument("--report", type=Path, help="Write a Markdown update report")
    parser.add_argument(
        "--json", action="store_true", help="Print machine-readable update data"
    )
    parser.add_argument(
        "--jobs", type=int, default=4, help="Package updates to resolve in parallel"
    )
    args = parser.parse_args()

    repo_root = REPO_ROOT
    package_configs = load_manifest(repo_root / args.manifest)
    selected = args.packages or [
        name
        for name, config in package_configs.items()
        if config.get("publish", {}).get("source", {}).get("type") != "sublime"
    ]
    missing = [name for name in selected if name not in package_configs]
    if missing:
        raise RuntimeError(f"unknown package(s) in manifest: {', '.join(missing)}")

    jobs = max(1, min(args.jobs, len(selected)))
    if jobs == 1:
        updates = [
            prepare_named_update(repo_root, package_configs, name) for name in selected
        ]
    else:
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            updates = list(
                executor.map(
                    lambda name: prepare_named_update(repo_root, package_configs, name),
                    selected,
                )
            )
    validation = []

    if args.verify:
        failures = []
        for update in updates:
            failures.extend(
                f"{update.name}: {problem}" for problem in verify_update(update)
            )
        if failures:
            raise RuntimeError("verification failed:\n" + "\n".join(failures))
        validation.append(
            "Current versions, assets, and hashes match selected releases"
        )
    elif not args.dry_run:
        for update in updates:
            if update.changed:
                update.file.write_text(update.text)

    changed = [update for update in updates if update.changed]

    if not args.dry_run and not args.verify:
        for update in changed:
            if "flake" in update.sources:
                run_command(
                    ["nix", "flake", "update", update.sources["flake"]["input"]]
                )

    if args.check and not args.dry_run:
        run_command(["nix", "flake", "check"])
        validation.append("`nix flake check` passed")

    if args.build and not args.dry_run:
        for update in changed:
            run_command(["nix", "build", f".#{update.name}"])
            validation.append(f"`nix build .#{update.name}` passed")
            if args.smoke_test:
                output = run_smoke_test(
                    update.name, package_configs[update.name], update.new_version
                )
                if output is not None:
                    validation.append(f"Smoke test for `{update.name}` passed")

    if args.report:
        report_path = repo_root / args.report
        report_path.write_text(render_report(updates, validation))

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "name": update.name,
                        "oldVersion": update.old_version,
                        "newVersion": update.new_version,
                        "tag": update.tag,
                        "changed": update.changed,
                        "sources": update.sources,
                    }
                    for update in updates
                ],
                indent=2,
            )
        )
    else:
        for update in updates:
            status = "update available" if update.changed else "current"
            print(
                f"{update.name}: {update.old_version} -> {update.new_version} ({status})"
            )
            if "flake" in update.sources:
                print(
                    f"  flake input: {update.sources['flake']['input']} ({update.tag})"
                )
                continue
            if "source" in update.sources:
                source = update.sources["source"]
                print(f"  source: {source['rev']} {source['hash']}")
                continue
            for system, source in update.sources.items():
                print(f"  {system}: {source['asset']} {source['hash']}")

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RuntimeError as error:
        print(f"error: {error}", file=sys.stderr)
        sys.exit(1)
