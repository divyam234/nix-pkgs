#!/usr/bin/env python3
"""Keep the two most recently published releases per managed package."""

import argparse
import json
import re
from pathlib import Path
import subprocess
import yaml


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def retention_plan(releases, packages, keep=2):
    retained, deleted = [], []
    for prefix, pinned in packages.items():
        group = sorted(
            (
                r
                for r in releases
                if not r["draft"]
                and r["tag_name"].startswith(prefix)
                and r["tag_name"][len(prefix) :][:1].isdigit()
                and r["published_at"]
            ),
            key=lambda r: (r["published_at"], r["id"]),
            reverse=True,
        )
        protected = {r["tag_name"] for r in group[:keep]} | {pinned}
        for release in group:
            (retained if release["tag_name"] in protected else deleted).append(release)
    return retained, deleted


def orphan_tags(tags, releases, packages):
    protected = {r["tag_name"] for r in releases} | set(packages.values())
    return sorted(
        tag
        for tag in tags
        if tag not in protected
        and any(
            re.fullmatch(
                re.escape(prefix) + r"[0-9]+(?:\.[0-9]+)+(?:-[A-Za-z0-9.]+)?", tag
            )
            for prefix in packages
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument(
        "--apply", action="store_true", help="Actually delete old releases"
    )
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    manifest = yaml.safe_load((root / "updates.yml").read_text())["packages"]
    packages = {}
    for config in manifest.values():
        if config.get("repo") != args.repo or not config.get("file", "").endswith(
            ".json"
        ):
            continue
        prefix = config["tagPrefix"]
        if not prefix or prefix in packages:
            raise ValueError("Missing or duplicate release prefix")
        metadata = json.loads((root / config["file"]).read_text())
        packages[prefix] = metadata.get("releaseTag") or prefix + metadata["version"]
    if not packages:
        raise ValueError("No managed release families found")
    pages = json.loads(
        gh("api", "--paginate", "--slurp", f"repos/{args.repo}/releases?per_page=100")
    )
    releases = [r for page in pages for r in page]
    retained, deleted = retention_plan(releases, packages)
    tag_pages = json.loads(
        gh("api", "--paginate", "--slurp", f"repos/{args.repo}/tags?per_page=100")
    )
    tags = {tag["name"] for page in tag_pages for tag in page}
    old_tags = orphan_tags(tags, releases, packages)
    old_tags += [r["tag_name"] for r in deleted if r["tag_name"] in tags]
    for release in retained:
        print("KEEP", release["tag_name"], flush=True)
    for release in deleted:
        print(
            "DELETE" if args.apply else "WOULD DELETE", release["tag_name"], flush=True
        )
        if args.apply:
            # Remove the release before its tag.
            gh(
                "api",
                "--method",
                "DELETE",
                f"repos/{args.repo}/releases/{release['id']}",
            )
    print(
        f"Retained {len(retained)}; {'deleted' if args.apply else 'would delete'} {len(deleted)}"
    )
    for tag in sorted(set(old_tags)):
        print("DELETE TAG" if args.apply else "WOULD DELETE TAG", tag, flush=True)
        if args.apply:
            # Recheck in case a publisher created a release since listing tags.
            current = json.loads(
                gh(
                    "api",
                    "--paginate",
                    "--slurp",
                    f"repos/{args.repo}/releases?per_page=100",
                )
            )
            if any(r["tag_name"] == tag for page in current for r in page):
                print("SKIP TAG with release", tag, flush=True)
                continue
            gh("api", "--method", "DELETE", f"repos/{args.repo}/git/refs/tags/{tag}")


if __name__ == "__main__":
    main()
