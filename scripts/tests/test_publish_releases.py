import importlib.util
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "publish_releases", Path(__file__).resolve().parents[1] / "publish-releases.py"
)
publish = importlib.util.module_from_spec(spec)
spec.loader.exec_module(publish)


def add_member(archive, name, data=b"x"):
    info = tarfile.TarInfo(name)
    info.size = len(data)
    archive.addfile(info, io.BytesIO(data))


class PublisherTests(unittest.TestCase):
    def test_manifest_publishers(self):
        packages = publish.manifest()
        publishers = publish.publishers(packages, "all", "divyam234/nix-pkgs")
        self.assertEqual(
            set(publishers),
            {"rclone", "nordvpn", "ida-pro", "tern", "sublime"},
        )
        for name in ("ida-pro", "tern", "sublime"):
            self.assertIn(
                name, publish.publishers(packages, name, "divyam234/nix-pkgs")
            )

    def test_one_job_per_package(self):
        packages = publish.publishers(publish.manifest(), "all", "divyam234/nix-pkgs")

        def resolve(cfg, requested, magnet):
            source_type = cfg["publish"]["source"]["type"]
            if source_type == "hexrays":
                version = "9.5"
            elif source_type == "sublime":
                version = "9999"
            else:
                version = "99.0.0"
            result = {
                "type": source_type,
                "tag": version,
                "version": version,
                "release": cfg["tagPrefix"] + version,
            }
            if source_type == "github":
                result["repo"] = cfg["publish"]["source"]["repo"]
            if source_type == "hexrays":
                result.update(
                    magnet="",
                    torrent="https://example.invalid/ida.torrent",
                    date="2026-01-02",
                )
            return result

        with (
            patch.object(publish, "api", return_value=[[]]),
            patch.object(publish, "resolve_source", side_effect=resolve),
        ):
            jobs = publish.discover(packages, "divyam234/nix-pkgs", "")
        self.assertEqual(len(jobs), len(packages))
        self.assertEqual({job["package"] for job in jobs}, set(packages))
        for job in jobs:
            expected = (
                {"x86_64-linux"}
                if job["package"] == "sublime"
                else {"x86_64-linux", "aarch64-linux"}
            )
            self.assertEqual(set(job["systems"]), expected)
            self.assertNotIn("runner", job)
        ida = next(job for job in jobs if job["package"] == "ida-pro")
        self.assertEqual(ida["torrent"], "https://example.invalid/ida.torrent")

    def test_version_for(self):
        cfg = {"tagPrefix": "pkg-v", "publish": {"source": {"tagPrefix": "v"}}}
        tags = ["v1.2.3", "v1.10.0", "nightly"]
        self.assertEqual(
            publish.version_for(cfg, tags),
            ("v1.10.0", "1.10.0", "pkg-v1.10.0"),
        )
        self.assertEqual(publish.version_for(cfg, tags, "1.2.3")[2], "pkg-v1.2.3")
        with self.assertRaises(ValueError):
            publish.version_for(cfg, tags, "1.2.4")

    def test_verify_custom_root_and_required(self):
        cfg = {
            "assets": {
                "x86_64-linux": {"name": "ida-pro-{version}-x86_64-linux.tar.gz"},
                "aarch64-linux": {"name": "ida-pro-{version}-aarch64-linux.tar.gz"},
            },
            "publish": {
                "archive": {
                    "root": "ida-pro-{version}",
                    "required": ["ida"],
                }
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for asset in publish.asset_names(cfg, "9.5").values():
                with tarfile.open(directory / asset, "w:gz") as archive:
                    add_member(archive, "ida-pro-9.5/ida")
            assets = publish.verify(cfg, directory, "9.5")
            self.assertEqual(len(assets), 3)
            self.assertTrue((directory / "checksums.txt").is_file())

    def test_hexrays_parse(self):
        page = """
        <details class="rel">
          <span class="ver">IDA Pro 9.6 Beta SP 2</span>
          <span class="date">2026-01-02</span>
          <a href="magnet:?xt=example">magnet</a>
          <a href="/files/ida.torrent">torrent</a>
        </details>
        """
        cfg = {"publish": {"source": {"type": "hexrays", "url": "https://hexrays.su/"}}}
        response = io.BytesIO(page.encode())
        with patch.object(publish.urllib.request, "urlopen", return_value=response):
            info = publish.hexrays_release(cfg)
        self.assertEqual(info["version"], "9.6-beta")
        self.assertEqual(info["date"], "2026-01-02")
        self.assertEqual(info["magnet"], "magnet:?xt=example")
        self.assertEqual(info["torrent"], "https://hexrays.su/files/ida.torrent")


if __name__ == "__main__":
    unittest.main()
