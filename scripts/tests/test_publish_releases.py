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
        self.assertEqual(set(publishers), {"rclone", "nordvpn", "ida-pro", "tern"})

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
