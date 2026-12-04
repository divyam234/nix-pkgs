import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "update_releases", Path(__file__).with_name("update-releases.py")
)
updater = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = updater
spec.loader.exec_module(updater)


class FlakeReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.config = {
            "source": "github-release-flake",
            "repo": "noctalia-dev/luciole",
            "file": "flake.nix",
            "input": "luciole",
            "tagPrefix": "v",
        }
        self.original = '''{
  inputs = {
    luciole = {
      url = "github:noctalia-dev/luciole/v1.0.0";
      inputs.nixpkgs.follows = "nixpkgs";
    };
    other.url = "github:example/other/v1.0.0";
  };
}
'''
        (self.root / "flake.nix").write_text(self.original)

    def prepare(self, releases):
        with patch.object(updater, "run_gh_selected_releases", return_value=releases):
            return updater.prepare_update(self.root, "luciole", self.config)

    def release(self, tag, **kwargs):
        return {"tag_name": tag, "draft": False, "prerelease": False, **kwargs}

    def test_selects_stable_release_and_only_changes_target_input(self):
        update = self.prepare([
            self.release("v1.1.0"),
            self.release("v2.0.0-beta.1", prerelease=True),
            self.release("v3.0.0", draft=True),
        ])
        self.assertEqual(update.new_version, "1.1.0")
        self.assertEqual(update.text, self.original.replace(
            "noctalia-dev/luciole/v1.0.0", "noctalia-dev/luciole/v1.1.0"
        ))
        self.assertEqual((self.root / "flake.nix").read_text(), self.original)

    def test_current_release_is_unchanged(self):
        self.assertFalse(self.prepare([self.release("v1.0.0")]).changed)

    def test_refuses_downgrade(self):
        with self.assertRaisesRegex(RuntimeError, "refusing to downgrade"):
            self.prepare([self.release("v0.9.0")])

    def test_verify_detects_outdated_tag(self):
        update = self.prepare([self.release("v1.1.0")])
        self.assertTrue(updater.verify_update(update))
        update.file.write_text(update.text)
        self.assertEqual(updater.verify_update(update), [])

    def test_apply_refreshes_lock_but_dry_run_and_verify_do_not(self):
        for mode in ([], ["--dry-run"], ["--verify"]):
            with self.subTest(mode=mode):
                (self.root / "flake.nix").write_text(self.original)
                update = self.prepare([self.release("v1.1.0")])
                with (
                    patch.object(updater, "REPO_ROOT", self.root),
                    patch.object(updater, "load_manifest", return_value={"luciole": self.config}),
                    patch.object(updater, "prepare_named_update", return_value=update),
                    patch.object(updater, "run_command") as command,
                    patch.object(sys, "argv", ["update-releases.py", "--json", *mode]),
                ):
                    if mode == ["--verify"]:
                        with self.assertRaisesRegex(RuntimeError, "verification failed"):
                            updater.main()
                    else:
                        updater.main()
                    if not mode:
                        command.assert_called_once_with(["nix", "flake", "update", "luciole"])
                        self.assertEqual(update.file.read_text(), update.text)
                    else:
                        command.assert_not_called()
                        self.assertEqual(update.file.read_text(), self.original)


if __name__ == "__main__":
    unittest.main()
