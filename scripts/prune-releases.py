#!/usr/bin/env python3
"""Keep the two most recently published releases per managed package."""

import argparse
import json
from pathlib import Path
import subprocess
import yaml


def gh(*args):
    return subprocess.check_output(["gh", *args], text=True)


def retention_plan(releases, packages, keep=2):
    retained, deleted = [], []
    for prefix, pinned in packages.items():
        group = sorted(
            (r for r in releases if not r["draft"] and r["tag_name"].startswith(prefix)
             and r["tag_name"][len(prefix):][:1].isdigit() and r["published_at"]),
            key=lambda r: (r["published_at"], r["id"]), reverse=True,
        )
        protected = {r["tag_name"] for r in group[:keep]} | {pinned}
        for release in group:
            (retained if release["tag_name"] in protected else deleted).append(release)
    return retained, deleted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--apply", action="store_true", help="Actually delete old releases")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent.parent
    manifest = yaml.safe_load((root / "updates.yml").read_text())["packages"]
    packages = {}
    for config in manifest.values():
        if config.get("repo") != args.repo:
            continue
        prefix = config["tagPrefix"]
        if not prefix or prefix in packages:
            raise ValueError("Missing or duplicate release prefix")
        metadata = json.loads((root / config["file"]).read_text())
        packages[prefix] = metadata.get("releaseTag") or prefix + metadata["version"]
    if not packages:
        raise ValueError("No managed release families found")
    pages = json.loads(gh("api", "--paginate", "--slurp",
                          f"repos/{args.repo}/releases?per_page=100"))
    releases = [r for page in pages for r in page]
    retained, deleted = retention_plan(releases, packages)
    for release in retained:
        print("KEEP", release["tag_name"], flush=True)
    for release in deleted:
        print("DELETE" if args.apply else "WOULD DELETE", release["tag_name"], flush=True)
        if args.apply:
            # Delete the release and its assets, not the underlying Git tag.
            gh("api", "--method", "DELETE", f"repos/{args.repo}/releases/{release['id']}")
    print(f"Retained {len(retained)}; {'deleted' if args.apply else 'would delete'} {len(deleted)}")


if __name__ == "__main__":
    main()
