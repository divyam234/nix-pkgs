import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "update_releases", Path(__file__).resolve().parents[1] / "update-releases.py"
)
updater = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = updater
spec.loader.exec_module(updater)


class MetadataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.path = self.root / "source.json"

    def write(self, data):
        self.path.write_text(updater.render_metadata(data))

    def assert_update(self, update, expected):
        self.assertTrue(update.changed)
        self.assertEqual(json.loads(update.text), expected)
        self.assertTrue(updater.verify_update(update))
        self.path.write_text(update.text)
        self.assertEqual(updater.verify_update(update), [])

    def test_npm(self):
        self.write({"version": "1.0.0", "sources": {}})
        config = {
            "file": "source.json",
            "package": "example",
            "assets": {
                "x86_64-linux": {"url": "https://example.com/{version}/app.tar.gz"}
            },
        }
        with (
            patch.object(updater, "run_npm_latest", return_value={"version": "1.1.0"}),
            patch.object(updater, "prefetch_hash", return_value="new-hash"),
        ):
            update = updater.prepare_npm_update(self.root, "example", config)
        self.assert_update(
            update,
            {
                "version": "1.1.0",
                "sources": {
                    "x86_64-linux": {"asset": "app.tar.gz", "hash": "new-hash"}
                },
            },
        )

    def test_github_release(self):
        self.write({"version": "1.0.0", "sources": {}, "releaseTag": "v1.0.0"})
        config = {
            "file": "source.json",
            "repo": "example/app",
            "tagPrefix": "v",
            "version": {"source": "tag"},
            "downloadTagField": "releaseTag",
            "assets": {"x86_64-linux": {"name": "app-{version}.tar.gz"}},
        }
        release = {
            "tag_name": "v1.1.0",
            "assets": [
                {
                    "name": "app-1.1.0.tar.gz",
                    "browser_download_url": "https://example.com/app.tar.gz",
                }
            ],
        }
        with (
            patch.object(updater, "run_gh_selected_releases", return_value=[release]),
            patch.object(updater, "select_release", return_value=release),
            patch.object(updater, "prefetch_hash", return_value="new-hash"),
        ):
            update = updater.prepare_update(self.root, "example", config)
        self.assert_update(
            update,
            {
                "version": "1.1.0",
                "releaseTag": "v1.1.0",
                "sources": {
                    "x86_64-linux": {"asset": "app-1.1.0.tar.gz", "hash": "new-hash"}
                },
            },
        )

    def test_github_tag(self):
        self.write({"version": "0.6.14", "rev": "old", "hash": "old-hash"})
        config = {
            "source": "github-tag",
            "file": "source.json",
            "repo": "example/app",
            "tagPrefix": "v",
            "version": {"source": "tag"},
        }
        release = {"tag_name": "v0.7.0"}
        with (
            patch.object(updater, "run_gh_selected_releases", return_value=[release]),
            patch.object(updater, "select_release", return_value=release),
            patch.object(updater, "run_gh_commit", return_value={"sha": "new"}),
            patch.object(updater, "prefetch_github_source", return_value="new-hash"),
        ):
            update = updater.prepare_update(self.root, "example", config)
        self.assert_update(
            update,
            {"version": "0.7.0", "rev": "new", "hash": "new-hash"},
        )

    def test_github_head(self):
        self.write({"version": "1.0.0", "rev": "old", "hash": "old-hash"})
        config = {"file": "source.json", "repo": "example/app", "archive": True}
        commit = {
            "sha": "new",
            "commit": {"committer": {"date": "2026-12-15T00:00:00Z"}},
        }
        with (
            patch.object(updater, "run_gh_commit", return_value=commit),
            patch.object(updater, "prefetch_hash", return_value="new-hash"),
        ):
            update = updater.prepare_github_head_update(self.root, "example", config)
        self.assert_update(
            update,
            {"version": "1.0.0-unstable-2026-12-15", "rev": "new", "hash": "new-hash"},
        )


if __name__ == "__main__":
    unittest.main()
