#!/usr/bin/env python3
"""Manifest-driven publishing for authorized source builds."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile

import yaml

PLATFORMS = {
    "x86_64-linux": ("amd64", "ubuntu-latest"),
    "aarch64-linux": ("arm64", "ubuntu-24.04-arm"),
}
ROOT = Path(__file__).resolve().parent.parent


def run(*args, cwd=None, env=None, capture=False):
    return subprocess.run(args, cwd=cwd, env=env, check=True, text=True,
                          stdout=subprocess.PIPE if capture else None).stdout


def api(path, *, source=False):
    env = os.environ.copy()
    if source:
        if env.get("SOURCE_TOKEN"):
            env["GH_TOKEN"] = env["SOURCE_TOKEN"]
        elif env.get("GITHUB_ACTIONS") == "true":
            raise ValueError("Private source requires SOURCE_TOKEN")
        # Local discovery may use the already authenticated gh CLI.
    return json.loads(run("gh", "api", "--paginate", "--slurp", path, env=env, capture=True))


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
        if not re.fullmatch(r"[a-z0-9-]+", name) or cfg["repo"] != repo:
            raise ValueError("Invalid publishing name or destination")
        if pub["source"]["type"] != "github" or not re.fullmatch(
            r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", pub["source"]["repo"]
        ):
            raise ValueError(f"{name}: unsupported source")
        if pub["build"]["type"] not in {"go", "command"}:
            raise ValueError(f"{name}: unsupported build type")
        if pub["build"]["strategy"] not in {"native", "cross"}:
            raise ValueError(f"{name}: unsupported build strategy")
        if not cfg["assets"] or not set(cfg["assets"]) <= PLATFORMS.keys():
            raise ValueError(f"{name}: unsupported platforms")
        result[name] = cfg
    return result


def version_for(cfg, tags, requested=""):
    source = cfg["publish"]["source"]
    prefix = source.get("tagPrefix", "")
    valid = [tag for tag in tags if re.fullmatch(re.escape(prefix) + r"[0-9]+\.[0-9]+\.[0-9]+", tag)]
    if requested:
        tag = requested if requested.startswith(prefix) else prefix + requested
        if tag not in valid:
            raise ValueError("Requested version is not an existing stable source tag")
    elif valid:
        tag = max(valid, key=lambda t: tuple(map(int, t[len(prefix):].split("."))))
    else:
        return None
    version = tag[len(prefix):]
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


def discover(packages, repo, requested, *, build_existing=False):
    existing = {r["tag_name"]: r for page in api(f"repos/{repo}/releases?per_page=100") for r in page}
    jobs = []
    for name, cfg in packages.items():
        upstream = cfg["publish"]["source"]["repo"]
        tags = [t["name"] for page in api(f"repos/{upstream}/tags?per_page=100", source=cfg["publish"]["source"].get("private", False)) for t in page]
        chosen = version_for(cfg, tags, requested)
        if chosen is None:
            continue
        tag, version, release = chosen
        pinned = json.loads((ROOT / cfg["file"]).read_text())["version"]
        if tuple(map(int, version.split("."))) < tuple(map(int, pinned.split("."))):
            if requested:
                raise ValueError(f"{name}: refusing to publish a version older than the current pin")
            continue
        if release in existing:
            if not existing[release]["draft"]:
                print(f"{name}: {release} already published", file=sys.stderr)
                if not build_existing:
                    continue
            else:
                raise ValueError(f"{release}: existing draft requires manual inspection")
        asset_names(cfg, version)
        strategy = cfg["publish"]["build"]["strategy"]
        groups = [list(cfg["assets"])] if strategy == "cross" else [[s] for s in cfg["assets"]]
        for systems in groups:
            jobs.append(dict(package=name, source_repo=upstream, source_tag=tag,
                             version=version, release_tag=release,
                             systems=systems, runner="ubuntu-latest" if strategy == "cross" else PLATFORMS[systems[0]][1],
                             artifact=name + "-" + PLATFORMS[systems[0]][0],
                             private=cfg["publish"]["source"].get("private", False)))
    return jobs


def checked_path(base, value):
    path = (base / value).resolve()
    if not path.is_relative_to(base.resolve()):
        raise ValueError(f"Path outside build directory: {value}")
    return path


def expand(value, values):
    return value.format_map(values)


def build(cfg, source, output, version, systems):
    spec = cfg["publish"]["build"]
    names = asset_names(cfg, version)
    if not systems or len(set(systems)) != len(systems) or not set(systems) <= names.keys():
        raise ValueError("Invalid build platform selection")
    for patch in spec.get("replacements", []):
        path = checked_path(source, patch["file"])
        content = path.read_text()
        if content.count(patch["old"]) != 1:
            raise ValueError(f"Expected exactly one replacement in {patch['file']}")
        path.write_text(content.replace(patch["old"], patch["new"]))
    if spec.get("dependencies"):
        run("sudo", "apt-get", "update")
        run("sudo", "apt-get", "install", "-y", *spec["dependencies"])
    for argv in spec.get("setup", []):
        run(*argv)
    output.mkdir(parents=True, exist_ok=True)
    for system in systems:
        arch = PLATFORMS[system][0]
        values = dict(version=version, arch=arch, system=system, source=str(source.resolve()))
        with tempfile.TemporaryDirectory() as temp:
            stage = Path(temp) / names[system].removesuffix(".tar.gz")
            stage.mkdir()
            values["stage"] = str(stage)
            env = os.environ.copy()
            for secret in ("GH_TOKEN", "SOURCE_TOKEN", "GITHUB_TOKEN"):
                env.pop(secret, None)
            env.update({k: expand(str(v), values) for k, v in spec.get("env", {}).items()})
            if spec["type"] == "go":
                env.update(GOOS="linux", GOARCH=arch)
            if spec["type"] == "go":
                for target in spec["targets"]:
                    dest = checked_path(stage, target["output"])
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    args = ["go", "build", "-trimpath"]
                    if spec.get("ldflags"):
                        args += ["-ldflags", expand(" ".join(spec["ldflags"]), values)]
                    run(*args, "-o", str(dest), target["source"], cwd=source, env=env)
            else:
                for argv in spec["commands"]:
                    run(*(expand(arg, values) for arg in argv), cwd=source, env=env)
            for item in cfg["publish"].get("archive", {}).get("copy", []):
                src = checked_path(source, expand(item["from"], values))
                dest = checked_path(stage, expand(item["to"], values))
                dest.parent.mkdir(parents=True, exist_ok=True)
                if src.is_dir():
                    shutil.copytree(src, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(src, dest)
            for item in cfg["publish"].get("archive", {}).get("glob", []):
                matches = sorted(source.glob(expand(item["from"], values)))
                if not matches:
                    raise ValueError("Archive glob matched no files")
                for src in matches:
                    src = checked_path(source, src.relative_to(source))
                    dest = checked_path(stage, str(Path(item["to"]) / (item.get("prefix", "") + src.name)))
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dest)
            if not any(p.is_file() for p in stage.rglob("*")):
                raise ValueError("Empty archive")
            with tarfile.open(output / names[system], "w:gz") as archive:
                archive.add(stage, arcname=stage.name)


def verify(cfg, directory, version):
    names = sorted(asset_names(cfg, version).values())
    if sorted(p.name for p in directory.glob("*.tar.gz")) != names:
        raise ValueError("Missing or unexpected release assets")
    for name in names:
        path = directory / name
        with tarfile.open(path, "r:gz") as archive:
            members = archive.getmembers()
            root = name.removesuffix(".tar.gz")
            if not members or any(
                m.name.split("/")[0] != root or ".." in Path(m.name).parts
                or not (m.isfile() or m.isdir()) for m in members
            ):
                raise ValueError(f"Unsafe archive layout: {name}")
            files = {m.name: m for m in members if m.isfile()}
            if not files:
                raise ValueError(f"Empty archive: {name}")
            for required in cfg["publish"]["archive"].get("required", []):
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
                out.write(f"{hashlib.file_digest(stream, 'sha256').hexdigest()}  {name}\n")
    return [directory / name for name in names] + [checksum]


def publish(cfg, repo, directory, version):
    assets = verify(cfg, directory, version)
    tag = cfg["tagPrefix"] + version
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", tag):
        raise ValueError("Invalid release tag")
    existing = [r for page in api(f"repos/{repo}/releases?per_page=100") for r in page]
    if any(r["tag_name"] == tag for r in existing):
        raise ValueError(f"Release {tag} already exists; refusing to overwrite")
    run("gh", "release", "create", tag, "--repo", repo, "--draft", "--prerelease",
        "--latest=false", "--title", tag, "--notes", "", "--target", os.environ["GITHUB_SHA"])
    run("gh", "release", "upload", tag, *map(str, assets), "--repo", repo)
    run("gh", "release", "edit", tag, "--repo", repo, "--draft=false", "--latest=false")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["plan", "build", "verify", "publish"])
    parser.add_argument("--repo", required=True)
    parser.add_argument("--package", default="all")
    parser.add_argument("--version", default="")
    parser.add_argument("--systems", default="[]")
    parser.add_argument("--build-existing", action="store_true", help="Include published versions for build-only validation")
    parser.add_argument("--source", type=Path, default=Path("source"))
    parser.add_argument("--output", type=Path, default=Path("dist"))
    args = parser.parse_args()
    packages = publishers(manifest(), args.package, args.repo)
    if args.action == "plan":
        if args.version and args.package == "all":
            parser.error("A version requires a single package")
        jobs = discover(packages, args.repo, args.version, build_existing=args.build_existing)
        print(json.dumps({"include": jobs}))
    else:
        cfg = packages[args.package]
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", args.version):
            parser.error("Invalid version")
        if args.action == "build":
            build(cfg, args.source, args.output, args.version, json.loads(args.systems))
        elif args.action == "verify":
            verify(cfg, args.output, args.version)
        else:
            publish(cfg, args.repo, args.output, args.version)


if __name__ == "__main__":
    main()
