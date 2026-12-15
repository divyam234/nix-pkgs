#!/usr/bin/env python3
"""Manifest-driven publishing for authorized source builds."""

import argparse
import hashlib
import html
import io
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import yaml

PLATFORMS = {
    "x86_64-linux": "amd64",
    "aarch64-linux": "arm64",
}
ROOT = Path(__file__).resolve().parent.parent
HEXRAYS_USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def run(*args, cwd=None, env=None, capture=False):
    return subprocess.run(
        args,
        cwd=cwd,
        env=env,
        check=True,
        text=True,
        stdout=subprocess.PIPE if capture else None,
    ).stdout


def api(path, *, source=False):
    env = os.environ.copy()
    if source:
        if env.get("SOURCE_TOKEN"):
            env["GH_TOKEN"] = env["SOURCE_TOKEN"]
        elif env.get("GITHUB_ACTIONS") == "true":
            raise ValueError("Private source requires SOURCE_TOKEN")
        # Local discovery may use the already authenticated gh CLI.
    return json.loads(
        run("gh", "api", "--paginate", "--slurp", path, env=env, capture=True)
    )


def manifest():
    return yaml.safe_load((ROOT / "updates.yml").read_text())["packages"]


def publishers(packages, selected, repo):
    names = [name for name, cfg in packages.items() if "publish" in cfg]
    if selected != "all":
        if selected not in names:
            raise ValueError(f"Unknown publisher: {selected}")
        names = [selected]
    result = {}
    for name in names:
        cfg = packages[name]
        pub = cfg["publish"]
        source = pub["source"]
        build = pub["build"]
        source_type = source.get("type")
        if not re.fullmatch(r"[a-z0-9-]+", name) or cfg["repo"] != repo:
            raise ValueError("Invalid publishing name or destination")
        if source_type not in {"github", "stencil", "hexrays", "sublime"}:
            raise ValueError(f"{name}: unsupported source")
        if build.get("type") not in {"go", "command", "import", "installer", "updater"}:
            raise ValueError(f"{name}: unsupported build type")
        if source_type == "sublime":
            if build.get("type") != "updater":
                raise ValueError(f"{name}: sublime sources require updater builds")
            if not source.get("url") or not source.get("download"):
                raise ValueError(f"{name}: sublime source requires url and download")
            result[name] = cfg
            continue
        if not cfg.get("assets") or not set(cfg["assets"]) <= PLATFORMS.keys():
            raise ValueError(f"{name}: unsupported platforms")
        if source_type == "github":
            if not re.fullmatch(
                r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source.get("repo", "")
            ):
                raise ValueError(f"{name}: unsupported source")
            if build.get("type") not in {"go", "command"}:
                raise ValueError(f"{name}: GitHub sources require go or command builds")
        elif source_type == "stencil":
            if build.get("type") != "import":
                raise ValueError(f"{name}: stencil sources require import builds")
            if not source.get("product") or not source.get("arches"):
                raise ValueError(f"{name}: stencil source requires product and arches")
            if not set(cfg["assets"]) <= set(source["arches"]):
                raise ValueError(f"{name}: stencil arches do not cover assets")
        else:
            if build.get("type") != "installer":
                raise ValueError(f"{name}: hexrays sources require installer builds")
            installers = build.get("installers", {})
            if not set(cfg["assets"]) <= set(installers):
                raise ValueError(f"{name}: hexrays installers do not cover assets")
        for system, spec in cfg["assets"].items():
            if not isinstance(spec, dict) or "name" not in spec:
                raise ValueError(f"{name}: publisher assets require explicit names")
        result[name] = cfg
    return result


def version_for(cfg, tags, requested=""):
    source = cfg["publish"]["source"]
    prefix = source.get("tagPrefix", "")
    valid = [
        tag
        for tag in tags
        if re.fullmatch(re.escape(prefix) + r"[0-9]+\.[0-9]+\.[0-9]+", tag)
    ]
    if requested:
        tag = requested if requested.startswith(prefix) else prefix + requested
        if tag not in valid:
            raise ValueError("Requested version is not an existing stable source tag")
    elif valid:
        tag = max(valid, key=lambda t: tuple(map(int, t[len(prefix) :].split("."))))
    else:
        return None
    version = tag[len(prefix) :]
    return tag, version, cfg["tagPrefix"] + version


def asset_names(cfg, version):
    names = {}
    for system, spec in cfg["assets"].items():
        name = spec["name"].format(version=version)
        if not re.fullmatch(r"[A-Za-z0-9_.-]+\.tar\.gz", name):
            raise ValueError("Invalid archive name")
        names[system] = name
    if len(set(names.values())) != len(names):
        raise ValueError("Duplicate asset name")
    return names


def version_key(version):
    return tuple(int(part) for part in re.findall(r"[0-9]+", version))


class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme != "https":
            raise ValueError("Refusing a non-HTTPS download redirect")
        redirected = super().redirect_request(req, fp, code, msg, headers, newurl)
        if (
            urllib.parse.urlsplit(newurl).netloc
            != urllib.parse.urlsplit(req.full_url).netloc
        ):
            redirected.remove_header("Cookie")
        return redirected


def open_url(url, cookie=""):
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
    }
    if cookie:
        headers["Cookie"] = cookie
    request = urllib.request.Request(url, headers=headers)
    return urllib.request.build_opener(SafeRedirect()).open(request, timeout=120)


def stencil_release(cfg):
    source = cfg["publish"]["source"]
    base = source.get("url", "https://build.stencil.so").rstrip("/")
    secret = source.get("secret", "STENCIL_COOKIE")
    cookie = os.environ.get(secret, "").strip()
    if not cookie or "\n" in cookie or "\r" in cookie:
        raise ValueError(f"{secret} must contain a single raw Cookie header value")
    base_url = urllib.parse.urlsplit(base)
    if base_url.scheme != "https":
        raise ValueError("Stencil source URL must use HTTPS")
    try:
        with open_url(f"{base}/api/products", cookie) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        raise ValueError(
            f"Stencil request failed (HTTP {error.code}); check {secret} and product access"
        ) from None
    products = [
        product
        for product in data.get("products", [])
        if product.get("id") == source["product"]
    ]
    if len(products) != 1 or not products[0].get("access"):
        raise ValueError(f"Stencil account does not have access to {source['product']}")
    release = products[0].get("latest") or {}
    version = release.get("version", "")
    if release.get("channel") != "stable" or not re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+", version
    ):
        raise ValueError("Expected a stable semantic product version")
    expected = asset_names(cfg, version)
    files = {}
    for system, expected_name in expected.items():
        arch = str(source["arches"][system])
        matches = [
            item
            for item in release.get("files", [])
            if item.get("platform") == "linux"
            and str(item.get("arch")) == arch
            and item.get("kind") == "archive"
        ]
        if len(matches) != 1:
            available = [
                "/".join(
                    str(value)
                    if re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", str(value))
                    else "unknown"
                    for value in (
                        item.get("platform", ""),
                        item.get("arch", ""),
                        item.get("kind", ""),
                    )
                )
                for item in release.get("files", [])
            ]
            raise ValueError(
                f"Expected exactly one glibc Linux archive for {arch}; found {len(matches)}. "
                f"Available platform/arch/kind: {', '.join(available)}"
            )
        item = matches[0]
        if item.get("name") != expected_name:
            raise ValueError(f"Unexpected archive name for {arch}")
        if not re.fullmatch(r"[0-9a-f]{64}", str(item.get("sha256", ""))):
            raise ValueError(f"Invalid SHA-256 for {arch}")
        url = urllib.parse.urljoin(base + "/", str(item.get("url", "")))
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "https" or parsed.netloc != base_url.netloc:
            raise ValueError("Expected a Stencil download URL")
        files[system] = {
            "name": expected_name,
            "url": url,
            "sha256": item["sha256"],
            "size": item.get("size"),
        }
    return {"version": version, "release": release, "files": files, "base": base}


def clean_hexrays_version(raw):
    version = re.sub(r"^IDA(?:\s+Pro)?\s+", "", raw.strip())
    version = re.sub(r"\s+Beta\b", "-beta", version, flags=re.IGNORECASE)
    version = re.sub(r"\s+SP\s*\d+", "", version, flags=re.IGNORECASE)
    version = re.sub(r"\s*\(\s*Hotfix\s*\)\s*", "", version, flags=re.IGNORECASE)
    version = re.sub(r"\s*\(\s*[^)]+\s*\)\s*", "", version)
    version = version.replace(" ", "")
    version = re.sub(r"[()]", "", version)
    version = re.sub(r"[^A-Za-z0-9._-]", "-", version)
    version = re.sub(r"-+", "-", version).strip("-")
    return version


def sanitize_requested_version(raw):
    version = re.sub(r"[()]", "", raw.strip())
    version = re.sub(r"[^A-Za-z0-9._-]", "-", version)
    version = re.sub(r"-+", "-", version).strip("-")
    return version


def strip_html(value):
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def hexrays_release(cfg):
    source = cfg["publish"]["source"]
    url = source.get("url", "https://hexrays.su/")
    request = urllib.request.Request(url, headers={"User-Agent": HEXRAYS_USER_AGENT})
    html_text = urllib.request.urlopen(request, timeout=30).read().decode()
    match = re.search(
        r'<details\b[^>]*\bclass=["\'][^"\']*\brel\b[^"\']*["\'][^>]*>.*?</details>',
        html_text,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return None
    block = match.group(0)
    ver_match = re.search(
        r'<span\b[^>]*\bclass=["\'][^"\']*\bver\b[^"\']*["\'][^>]*>(.*?)</span>',
        block,
        re.DOTALL | re.IGNORECASE,
    )
    date_match = re.search(
        r'<span\b[^>]*\bclass=["\'][^"\']*\bdate\b[^"\']*["\'][^>]*>(.*?)</span>',
        block,
        re.DOTALL | re.IGNORECASE,
    )
    magnet_match = re.search(
        r'<a\b[^>]*\bhref=["\'](magnet:[^"\']+)["\']', block, re.IGNORECASE
    )
    torrent_match = re.search(
        r'<a\b[^>]*\bhref=["\']([^"\']+\.torrent)["\']', block, re.IGNORECASE
    )
    if not ver_match or not magnet_match:
        raise ValueError("Could not parse hexrays.su release block")
    version = clean_hexrays_version(strip_html(ver_match.group(1)))
    if not version:
        raise ValueError("Could not parse hexrays.su version")
    date = strip_html(date_match.group(1)) if date_match else ""
    magnet = html.unescape(magnet_match.group(1))
    torrent = (
        urllib.parse.urljoin(url, html.unescape(torrent_match.group(1)))
        if torrent_match
        else ""
    )
    return {"version": version, "date": date, "magnet": magnet, "torrent": torrent}


def latest_sublime_version(cfg):
    url = cfg["publish"]["source"]["url"]
    request = urllib.request.Request(url, headers={"User-Agent": HEXRAYS_USER_AGENT})
    with urllib.request.urlopen(request, timeout=30) as response:
        build = json.load(response).get("latest_version")
    if not isinstance(build, int) or build < 4000:
        raise ValueError(f"unexpected Sublime build number: {build!r}")
    return str(build)


def build_sublime(cfg, output, version, env=None):
    package_dir = ROOT / "pkgs" / "sublime"
    package_file = package_dir / "default.nix"
    patches_file = package_dir / "patches.json"
    text = package_file.read_text()
    match = re.search(r'(?m)^(\s*buildVersion = ")([0-9]+)(";)$', text)
    if match is None:
        raise RuntimeError("could not find buildVersion in Sublime package")
    current = match.group(2)
    candidate = output / "patches.json"
    if version_key(version) == version_key(current):
        candidate.write_bytes(patches_file.read_bytes())
        updated = text
    else:
        candidate.write_bytes(patches_file.read_bytes())
        url = cfg["publish"]["source"]["download"].format(version=version)
        result = run(
            sys.executable,
            str(package_dir / "gen_patches.py"),
            "update",
            "--ref-version",
            current,
            "--new-version",
            version,
            "--tarball",
            url,
            "--json-path",
            str(candidate),
            "--write",
            cwd=ROOT,
            env=env,
            capture=True,
        )
        if "UNVERIFIED-SIZE" in result:
            raise RuntimeError(
                "Sublime patch location has an unverified function size; review manually"
            )
        entry = json.loads(candidate.read_text())["versions"][version]
        current_entry = json.loads(patches_file.read_text())["versions"][current]
        if len(entry["patches"]) != len(current_entry["patches"]):
            raise RuntimeError("Sublime patch site count changed; review manually")
        updated = text[: match.start(2)] + version + text[match.end(2) :]
    (output / "default.nix").write_text(updated)

    original_patches = patches_file.read_bytes()
    original_package = package_file.read_bytes()
    try:
        patches_file.write_bytes(candidate.read_bytes())
        package_file.write_text(updated)
        with tempfile.TemporaryDirectory(prefix="sublime-check-") as temp_name:
            out_link = Path(temp_name) / "sublime"
            run(
                "nix",
                "build",
                ".#sublime",
                "--out-link",
                str(out_link),
                cwd=ROOT,
                env=env,
            )
            run(str(out_link / "bin" / "sublime_text"), "--version", cwd=ROOT, env=env)
    finally:
        patches_file.write_bytes(original_patches)
        package_file.write_bytes(original_package)


def verify_sublime(cfg, directory, version):
    package_file = directory / "default.nix"
    patches_file = directory / "patches.json"
    if not package_file.is_file() or not patches_file.is_file():
        raise ValueError("Missing Sublime update artifacts")
    match = re.search(r'(?m)^\s*buildVersion = "([0-9]+)";$', package_file.read_text())
    if match is None or match.group(1) != version:
        raise ValueError(
            "Sublime default.nix buildVersion does not match release version"
        )
    data = json.loads(patches_file.read_text())
    entry = data.get("versions", {}).get(version)
    if not isinstance(entry, dict) or not entry.get("patches"):
        raise ValueError("Sublime patches.json has no entry for release version")
    for patch in entry["patches"]:
        if not {"name", "offset", "original", "patched"} <= set(patch):
            raise ValueError("Sublime patch entry is missing required fields")
    return [package_file, patches_file]


def resolve_source(cfg, requested, magnet_override=""):
    source = cfg["publish"]["source"]
    source_type = source["type"]
    if source_type == "github":
        upstream = source["repo"]
        tags = [
            tag["name"]
            for page in api(
                f"repos/{upstream}/tags?per_page=100",
                source=source.get("private", False),
            )
            for tag in page
        ]
        chosen = version_for(cfg, tags, requested)
        if chosen is None:
            return None
        tag, version, release = chosen
        return {
            "type": "github",
            "tag": tag,
            "version": version,
            "release": release,
            "repo": upstream,
            "private": bool(source.get("private", False)),
        }
    if source_type == "sublime":
        version = (
            sanitize_requested_version(requested)
            if requested
            else latest_sublime_version(cfg)
        )
        if not re.fullmatch(r"[0-9]+", version):
            raise ValueError("Sublime version must be a build number")
        return {
            "type": "sublime",
            "tag": version,
            "version": version,
            "release": cfg["tagPrefix"] + version,
        }
    if source_type == "stencil":
        info = stencil_release(cfg)
        if requested and requested != info["version"]:
            raise ValueError(
                "Requested version is not the current stable source version"
            )
        return {
            "type": "stencil",
            "tag": info["version"],
            "version": info["version"],
            "release": cfg["tagPrefix"] + info["version"],
        }
    info = hexrays_release(cfg)
    if info is None:
        return None
    version = sanitize_requested_version(requested) if requested else info["version"]
    if not version:
        raise ValueError("Invalid IDA Pro version")
    return {
        "type": "hexrays",
        "tag": version,
        "version": version,
        "release": cfg["tagPrefix"] + version,
        "magnet": magnet_override,
        "torrent": info["torrent"],
        "date": info["date"],
    }


def discover(
    packages, repo, requested, *, build_existing=False, force=False, magnet=""
):
    existing = {
        release["tag_name"]: release
        for page in api(f"repos/{repo}/releases?per_page=100")
        for release in page
    }
    jobs = []
    for name, cfg in packages.items():
        resolved = resolve_source(cfg, requested, magnet)
        if resolved is None:
            continue
        version = resolved["version"]
        release = resolved["release"]
        tag = resolved["tag"]
        if resolved["type"] == "sublime":
            match = re.search(
                r'(?m)^\s*buildVersion = "([0-9]+)";$',
                (ROOT / cfg["file"]).read_text(),
            )
            if match is None:
                raise ValueError(f"{name}: could not find buildVersion")
            pinned = match.group(1)
            if version_key(version) < version_key(pinned):
                raise ValueError(
                    f"{name}: refusing to publish a version older than the current pin"
                )
            if version_key(version) == version_key(pinned) and not (
                build_existing or force
            ):
                continue
        else:
            pinned = json.loads((ROOT / cfg["file"]).read_text())["version"]
            if version_key(version) < version_key(pinned):
                if requested:
                    raise ValueError(
                        f"{name}: refusing to publish a version older than the current pin"
                    )
                continue
        if resolved["type"] != "sublime" and release in existing:
            if not existing[release]["draft"]:
                print(f"{name}: {release} already published", file=sys.stderr)
                if not (build_existing or force):
                    continue
            else:
                raise ValueError(
                    f"{release}: existing draft requires manual inspection"
                )
        if resolved["type"] != "sublime":
            asset_names(cfg, version)
        job = {
            "package": name,
            "source_type": resolved["type"],
            "build_type": cfg["publish"]["build"]["type"],
            "source_repo": resolved.get("repo", ""),
            "source_tag": tag,
            "version": version,
            "release_tag": release,
            "systems": (
                ["x86_64-linux"]
                if resolved["type"] == "sublime"
                else list(cfg["assets"])
            ),
            "artifact": name + "-assets",
            "private": resolved.get("private", False),
            "force": bool(force and not build_existing),
        }
        if resolved["type"] == "hexrays":
            job.update(
                magnet=resolved.get("magnet", ""),
                torrent=resolved.get("torrent", ""),
                date=resolved.get("date", ""),
            )
        jobs.append(job)
    return jobs


def checked_path(base, value):
    path = (base / value).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError(f"Path outside build directory: {value}")
    return path


def expand(value, values):
    return str(value).format_map(values)


def download_stencil_file(
    url, cookie, destination, expected_name, expected_sha256, expected_size
):
    digest = hashlib.sha256()
    size = 0
    try:
        with open_url(url, cookie) as response, destination.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                digest.update(chunk)
                size += len(chunk)
                output.write(chunk)
        if expected_size is not None and size != expected_size:
            raise ValueError("Downloaded archive size does not match upstream metadata")
        if digest.hexdigest() != expected_sha256:
            raise ValueError(
                "Downloaded archive SHA-256 does not match upstream metadata"
            )
    except Exception:
        destination.unlink(missing_ok=True)
        raise
    print(f"Verified {expected_name}")


def build_stencil(cfg, output, version, systems):
    info = stencil_release(cfg)
    if info["version"] != version:
        raise ValueError("Upstream Stencil version changed during the build")
    secret = cfg["publish"]["source"].get("secret", "STENCIL_COOKIE")
    cookie = os.environ.get(secret, "").strip()
    for system in systems:
        file = info["files"][system]
        download_stencil_file(
            file["url"],
            cookie,
            output / file["name"],
            file["name"],
            file["sha256"],
            file["size"],
        )
    release = info["release"]
    notes = (
        f"Tern {version}\n\nUpstream build: {release.get('id', '')}\n\n"
        f"Source: {info['base']}\n\n{release.get('notes', '')}\n"
    )
    (output / "release-notes.md").write_text(notes)


def extract_hexrays_installer(installer_path, content, env):
    header = installer_path.read_bytes()[:4]
    if header[:2] in (b"#!", b"# "):
        run(
            "sh",
            str(installer_path),
            "--noexec",
            "--target",
            str(content),
            env=env,
        )
        return
    if header[:4] == b"\x7fELF":
        machine = int.from_bytes(installer_path.read_bytes()[18:20], "little")
        host_machine = {"x86_64": 62, "aarch64": 183}.get(platform.machine())
        if machine == host_machine:
            installer_path.chmod(0o755)
            run(
                str(installer_path),
                "--mode",
                "unattended",
                "--unattendedmodeui",
                "none",
                "--prefix",
                str(content),
                env=env,
            )
            return
    data = installer_path.read_bytes()
    offset = data.find(b"\x1f\x8b\x08")
    if offset < 0:
        raise ValueError(
            f"No gzip payload found in {installer_path.name} for cross-architecture extraction"
        )
    with tarfile.open(fileobj=io.BytesIO(data[offset:]), mode="r:gz") as archive:
        archive.extractall(path=content)


def build_hexrays(
    cfg, system, output, version, magnet="", torrent="", date="", env=None
):
    spec = cfg["publish"]["build"]
    installer = spec["installers"][system]
    if not magnet and not torrent:
        info = hexrays_release(cfg)
        if info is None:
            raise ValueError("Could not discover IDA Pro torrent")
        torrent = info["torrent"]
    with tempfile.TemporaryDirectory(prefix="ida-release-") as temp_name:
        temp = Path(temp_name)
        torrent_dir = temp / "torrent"
        torrent_dir.mkdir()
        if magnet:
            run(
                "aria2c",
                "--seed-time=0",
                "--max-connection-per-server=16",
                "--split=16",
                "--dir",
                str(torrent_dir),
                magnet,
                env=env,
            )
        else:
            torrent_file = temp / "ida-pro.torrent"
            run(
                "curl",
                "--fail",
                "--location",
                "--retry",
                "3",
                "--user-agent",
                HEXRAYS_USER_AGENT,
                "--output",
                str(torrent_file),
                torrent,
                env=env,
            )
            listing = run(
                "aria2c", "--show-files", str(torrent_file), capture=True, env=env
            )
            selected = []
            for line in listing.splitlines():
                parts = line.split("|")
                if len(parts) < 2:
                    continue
                index = re.sub(r"[^0-9]", "", parts[0])
                path = parts[1].strip()
                if re.search(
                    rf"ida-pro_.*_{re.escape(installer)}\.run$", path
                ) or re.search(r"kg_patch/keygen\.js$", path):
                    if index:
                        selected.append(index)
            if len(selected) != 2:
                raise ValueError("Expected installer and keygen in torrent metadata")
            run(
                "aria2c",
                "--seed-time=0",
                "--max-connection-per-server=16",
                "--split=16",
                "--select-file=" + ",".join(selected),
                "--dir",
                str(torrent_dir),
                str(torrent_file),
                env=env,
            )
        installers = list(torrent_dir.rglob(f"ida-pro_*_{installer}.run"))
        keygens = list(torrent_dir.rglob("keygen.js"))
        if len(installers) != 1 or len(keygens) != 1:
            raise ValueError(
                f"Expected one {system} installer and keygen; found "
                f"{len(installers)} installers and {len(keygens)} keygens"
            )
        installer_path = installers[0].resolve()
        keygen_path = keygens[0].resolve()
        archive_cfg = cfg["publish"].get("archive", {})
        values = {
            "version": version,
            "system": system,
            "arch": PLATFORMS[system],
        }
        root_name = expand(archive_cfg.get("root", "ida-pro-{version}"), values)
        content = temp / "content" / root_name
        content.mkdir(parents=True)
        extract_hexrays_installer(installer_path, content, env)
        run("node", str(keygen_path), cwd=content, env=env)
        for required in archive_cfg.get("required", []):
            if not (content / expand(required, values)).is_file():
                raise ValueError(f"Missing {required} after installer extraction")
        with tarfile.open(output, "w:gz") as archive:
            archive.add(content, arcname=root_name)
    release_cfg = cfg["publish"].get("release", {})
    if release_cfg.get("notes"):
        (output.parent / "release-notes.md").write_text(
            expand(release_cfg["notes"], {"version": version, "date": date}) + "\n"
        )


def build(cfg, source, output, version, systems, *, magnet="", torrent="", date=""):
    source_cfg = cfg["publish"]["source"]
    source_type = source_cfg["type"]
    spec = cfg["publish"]["build"]
    archive_cfg = cfg["publish"].get("archive", {})
    names = None if source_type == "sublime" else asset_names(cfg, version)
    if source_type != "sublime" and (
        not systems
        or len(set(systems)) != len(systems)
        or not set(systems) <= names.keys()
    ):
        raise ValueError("Invalid build platform selection")
    base_env = os.environ.copy()
    for secret in ("GH_TOKEN", "SOURCE_TOKEN", "GITHUB_TOKEN", "STENCIL_COOKIE"):
        base_env.pop(secret, None)
    if spec.get("dependencies"):
        run("sudo", "apt-get", "update", env=base_env)
        run("sudo", "apt-get", "install", "-y", *spec["dependencies"], env=base_env)
    for argv in spec.get("setup", []):
        run(*argv, env=base_env)
    output.mkdir(parents=True, exist_ok=True)
    if source_type == "sublime":
        try:
            build_sublime(cfg, output, version, env=base_env)
        except Exception as error:  # noqa: BLE001
            (output / "default.nix").unlink(missing_ok=True)
            (output / "patches.json").unlink(missing_ok=True)
            message = str(error).replace("\n", " ")
            (output / "sublime-update-failed").write_text(message + "\n")
            print(
                f"::warning title=Sublime update skipped::{message}",
                flush=True,
            )
        return
    if source_type == "stencil":
        build_stencil(cfg, output, version, systems)
        return
    if source_type == "hexrays":
        for system in systems:
            build_hexrays(
                cfg,
                system,
                output / names[system],
                version,
                magnet=magnet,
                torrent=torrent,
                date=date,
                env=base_env,
            )
        return
    for patch in spec.get("replacements", []):
        path = checked_path(source, patch["file"])
        content = path.read_text()
        if content.count(patch["old"]) != 1:
            raise ValueError(f"Expected exactly one replacement in {patch['file']}")
        path.write_text(content.replace(patch["old"], patch["new"]))
    for system in systems:
        arch = PLATFORMS[system]
        values = dict(
            version=version, arch=arch, system=system, source=str(source.resolve())
        )
        with tempfile.TemporaryDirectory() as temp:
            root_name = (
                expand(archive_cfg["root"], values)
                if archive_cfg.get("root")
                else names[system].removesuffix(".tar.gz")
            )
            stage = Path(temp) / root_name
            stage.mkdir()
            values["stage"] = str(stage)
            env = base_env.copy()
            env.update(
                {k: expand(str(v), values) for k, v in spec.get("env", {}).items()}
            )
            env.update(
                {
                    k: expand(v, values)
                    for k, v in spec.get("platforms", {}).get(system, {}).items()
                }
            )
            if spec["type"] == "go":
                env.update(GOOS="linux", GOARCH=arch)
                for target in spec["targets"]:
                    dest = checked_path(stage, expand(target["output"], values))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    args = ["go", "build", "-trimpath"]
                    if spec.get("ldflags"):
                        args += ["-ldflags", expand(" ".join(spec["ldflags"]), values)]
                    run(
                        *args,
                        "-o",
                        str(dest),
                        expand(target["source"], values),
                        cwd=source,
                        env=env,
                    )
            else:
                for argv in spec["commands"]:
                    run(*(expand(arg, values) for arg in argv), cwd=source, env=env)
            for item in archive_cfg.get("copy", []):
                src = checked_path(source, expand(item["from"], values))
                dest = checked_path(stage, expand(item["to"], values))
                dest.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    shutil.copytree(src, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dest)
            for item in archive_cfg.get("glob", []):
                matches = sorted(source.glob(expand(item["from"], values)))
                if not matches:
                    raise ValueError("Archive glob matched no files")
                for src in matches:
                    src = checked_path(source, src.relative_to(source))
                    dest = checked_path(
                        stage,
                        str(
                            Path(expand(item["to"], values))
                            / (item.get("prefix", "") + src.name)
                        ),
                    )
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
            if not any(p.is_file() for p in stage.rglob("*")):
                raise ValueError("Empty archive")
            with tarfile.open(output / names[system], "w:gz") as archive:
                archive.add(stage, arcname=root_name)
    release_cfg = cfg["publish"].get("release", {})
    if release_cfg.get("notes"):
        (output / "release-notes.md").write_text(
            expand(release_cfg["notes"], {"version": version, "date": date}) + "\n"
        )


def verify(cfg, directory, version):
    if cfg.get("publish", {}).get("source", {}).get("type") == "sublime":
        failed = directory / "sublime-update-failed"
        if failed.exists():
            print(
                f"::warning title=Sublime update skipped::{failed.read_text().strip()}",
                flush=True,
            )
            return []
        return verify_sublime(cfg, directory, version)
    names_by_system = asset_names(cfg, version)
    names = sorted(names_by_system.values())
    if sorted(p.name for p in directory.glob("*.tar.gz")) != names:
        raise ValueError("Missing or unexpected release assets")
    archive_cfg = cfg["publish"].get("archive", {})
    for name in names:
        system = next(s for s, asset in names_by_system.items() if asset == name)
        values = dict(
            version=version,
            system=system,
            arch=PLATFORMS[system],
        )
        root = (
            expand(archive_cfg["root"], values)
            if archive_cfg.get("root")
            else name.removesuffix(".tar.gz")
        )
        path = directory / name
        with tarfile.open(path, "r:gz") as archive:
            members = archive.getmembers()
            if not members or any(
                m.name.split("/")[0] != root
                or ".." in Path(m.name).parts
                or not (m.isfile() or m.isdir())
                for m in members
            ):
                raise ValueError(f"Unsafe archive layout: {name}")
            files = {m.name: m for m in members if m.isfile()}
            if not files:
                raise ValueError(f"Empty archive: {name}")
            for required in archive_cfg.get("required", []):
                required = expand(required, values)
                if root + "/" + required not in files:
                    raise ValueError(f"Missing {required} in {name}")
            for member in files.values():
                with archive.extractfile(member) as stream:
                    while stream.read(1024 * 1024):
                        pass
    checksum = directory / "checksums.txt"
    with checksum.open("w") as out:
        for name in names:
            with (directory / name).open("rb") as stream:
                out.write(
                    f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {name}\n"
                )
    return [directory / name for name in names] + [checksum]


def publish(cfg, repo, directory, version, *, force=False, name=""):
    assets = verify(cfg, directory, version)
    if cfg.get("publish", {}).get("source", {}).get("type") == "sublime":
        if not assets:
            print(
                f"{name or 'sublime'}: update skipped after validation failure",
                file=sys.stderr,
            )
            return
        print(
            f"{name or 'sublime'}: in-tree update verified; metadata is committed by update-package",
            file=sys.stderr,
        )
        return
    tag = cfg["tagPrefix"] + version
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", tag):
        raise ValueError("Invalid release tag")
    existing = [r for page in api(f"repos/{repo}/releases?per_page=100") for r in page]
    found = next((r for r in existing if r["tag_name"] == tag), None)
    if found:
        if found.get("draft"):
            raise ValueError(f"{tag}: existing draft requires manual inspection")
        if not force:
            raise ValueError(f"Release {tag} already exists; refusing to overwrite")
    release_cfg = cfg["publish"].get("release", {})
    values = {"version": version, "package": name}
    title = expand(release_cfg.get("title", tag), values)
    notes_file = directory / "release-notes.md"
    if notes_file.exists():
        notes_args = ["--notes-file", str(notes_file)]
    elif release_cfg.get("notes"):
        notes_args = ["--notes", expand(release_cfg["notes"], values)]
    else:
        notes_args = ["--notes", ""]
    if found:
        run(
            "gh",
            "release",
            "upload",
            tag,
            *map(str, assets),
            "--repo",
            repo,
            "--clobber",
        )
        run(
            "gh",
            "release",
            "edit",
            tag,
            "--repo",
            repo,
            "--title",
            title,
            *notes_args,
            "--prerelease",
            "--latest=false",
        )
        return
    create = [
        "gh",
        "release",
        "create",
        tag,
        "--repo",
        repo,
        "--draft",
        "--prerelease",
        "--latest=false",
        "--title",
        title,
        *notes_args,
    ]
    if os.environ.get("GITHUB_SHA"):
        create += ["--target", os.environ["GITHUB_SHA"]]
    run(*create)
    run("gh", "release", "upload", tag, *map(str, assets), "--repo", repo)
    run(
        "gh",
        "release",
        "edit",
        tag,
        "--repo",
        repo,
        "--draft=false",
        "--prerelease",
        "--latest=false",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "build", "verify", "publish"])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--package", default="all")
    parser.add_argument("--version", default="")
    parser.add_argument("--systems", default="[]")
    parser.add_argument(
        "--build-existing",
        action="store_true",
        help="Include published versions for build-only validation",
    )
    parser.add_argument(
        "--force", action="store_true", help="Rebuild and overwrite an existing release"
    )
    parser.add_argument("--magnet", default="")
    parser.add_argument("--torrent", default="")
    parser.add_argument("--date", default="")
    parser.add_argument("--source", type=Path, default=Path("source"))
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    packages = publishers(manifest(), args.package, args.repo)
    if args.action == "plan":
        if args.version and args.package == "all":
            parser.error("A version requires a single package")
        jobs = discover(
            packages,
            args.repo,
            args.version,
            build_existing=args.build_existing,
            force=args.force,
            magnet=args.magnet or os.environ.get("MAGNET", ""),
        )
        print(json.dumps({"include": jobs}))
        return
    if args.package not in packages:
        parser.error("A concrete package is required")
    cfg = packages[args.package]
    source_type = cfg["publish"]["source"]["type"]
    if source_type == "hexrays":
        pattern = r"[A-Za-z0-9][A-Za-z0-9._-]*"
    elif source_type == "sublime":
        pattern = r"[0-9]+"
    else:
        pattern = r"[0-9]+\.[0-9]+\.[0-9]+"
    if not re.fullmatch(pattern, args.version):
        parser.error("Invalid version")
    if args.action == "build":
        build(
            cfg,
            args.source,
            args.output,
            args.version,
            json.loads(args.systems),
            magnet=args.magnet or os.environ.get("MAGNET", ""),
            torrent=args.torrent or os.environ.get("TORRENT", ""),
            date=args.date or os.environ.get("DATE", ""),
        )
    elif args.action == "verify":
        verify(cfg, args.output, args.version)
    else:
        publish(
            cfg,
            args.repo,
            args.output,
            args.version,
            force=args.force or os.environ.get("FORCE", "").lower() == "true",
            name=args.package,
        )


if __name__ == "__main__":
    main()
