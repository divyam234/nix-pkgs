import importlib.util
import io
import json
import sys
import tempfile
import tarfile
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

    def test_git_tag_updates_both_hashes_for_annotated_stable_tag(self):
        url = "https://example.com/app.git"
        self.write(
            {
                "version": "1.9.0",
                "url": url,
                "rev": "old",
                "hash": "old-hash",
                "vendorHash": "old-vendor-hash",
            }
        )
        refs = (
            "old\trefs/tags/v1.9.0\n"
            "tag-object\trefs/tags/v1.10.0\n"
            "commit\trefs/tags/v1.10.0^{}\n"
            "candidate\trefs/tags/v1.11.0-rc.1\n"
        )
        with (
            patch.object(updater, "run_command") as git,
            patch.object(
                updater,
                "prefetch_git_package_hash",
                side_effect=["new-hash", "new-vendor-hash"],
            ) as prefetch,
        ):
            git.return_value.stdout = refs
            update = updater.prepare_update(
                self.root,
                "example",
                {"source": "git-tag", "file": "source.json", "tagPrefix": "v"},
            )
        self.assertEqual(update.tag, "v1.10.0")
        self.assertEqual(prefetch.call_args_list[1].args[1]["hash"], "new-hash")
        self.assert_update(
            update,
            {
                "version": "1.10.0",
                "url": url,
                "rev": "commit",
                "hash": "new-hash",
                "vendorHash": "new-vendor-hash",
            },
        )

    def denial_config(self):
        manifest = updater.load_manifest(updater.REPO_ROOT / "updates.yml")
        return {**manifest["denial"], "file": "source.json"}

    def test_prefetch_accepts_archive_names_with_arch_epochs(self):
        url = "https://example.com/denial-flutter-engine-1:0.7.5.pkg.tar.zst"
        with patch.object(updater, "run_json", return_value={"hash": "hash"}) as request:
            self.assertEqual(updater.prefetch_hash(url), "hash")
        request.assert_called_once_with(
            ["nix", "store", "prefetch-file", "--json", "--name", "source", url]
        )

    def denial_database(self, shell_version="0.7.5-2", engine_version="1:0.7.2-3"):
        packages = {}
        for name, version in (
            ("denial", shell_version), ("denial-flutter-engine", engine_version)
        ):
            packages[name] = {
                "NAME": [name], "VERSION": [version], "ARCH": ["aarch64"],
                "FILENAME": [f"{name}-{version}-aarch64.pkg.tar.zst"],
                "SHA256SUM": ["00" * 32],
            }
        abi = ["denial-flutter-engine-abi=3.50.3.denial1"]
        packages["denial"]["DEPENDS"] = ["denial-flutter-engine", *abi]
        packages["denial-flutter-engine"]["PROVIDES"] = abi.copy()
        return packages

    def test_arch_database_reads_zstandard_metadata_without_extracting(self):
        packages = self.denial_database()
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:zst") as archive:
            for name, fields in packages.items():
                data = "\n\n".join(
                    f"%{key}%\n" + "\n".join(values) for key, values in fields.items()
                ).encode()
                entry = tarfile.TarInfo(f"{name}/desc")
                entry.size = len(data)
                archive.addfile(entry, io.BytesIO(data))
        self.assertEqual(updater.parse_arch_database(buffer.getvalue()), packages)

    def test_denial_database_request_identifies_updater(self):
        url = "https://packages.denialwm.org/arch/aarch64/denial.db"
        with (
            patch.object(updater.urllib.request, "urlopen") as request,
            patch.object(updater, "parse_arch_database", return_value={}),
        ):
            self.assertEqual(updater.fetch_arch_database(url), {})
        args, kwargs = request.call_args
        self.assertEqual(args[0].full_url, url)
        self.assertEqual(args[0].get_header("User-agent"), "nix-pkgs-updater/1.0")
        self.assertEqual(kwargs["timeout"], 30)

    def test_denial_updates_shell_and_engine_together(self):
        self.write({"version": "0.7.3", "sources": {}})
        config = self.denial_config()
        with (
            patch.object(
                updater,
                "fetch_arch_database",
                return_value=self.denial_database(),
            ) as database,
            patch.object(
                updater, "prefetch_hash", return_value="sha256-" + "A" * 43 + "="
            ) as prefetch,
        ):
            update = updater.prepare_update(self.root, "denial", config)
        base = "https://packages.denialwm.org/arch/aarch64"
        shell = "denial-0.7.5-2-aarch64.pkg.tar.zst"
        engine = "denial-flutter-engine-1:0.7.2-3-aarch64.pkg.tar.zst"
        hash_value = "sha256-" + "A" * 43 + "="
        self.assert_update(
            update,
            {
                "version": "0.7.5",
                "sources": {
                    "shell": {"asset": shell, "hash": hash_value, "url": f"{base}/{shell}"},
                    "engine": {"asset": engine, "hash": hash_value, "url": f"{base}/{engine}"},
                },
            },
        )
        database.assert_called_once_with(f"{base}/denial.db")
        self.assertEqual(update.tag, "0.7.5-2")
        self.assertEqual(
            [call.args[0] for call in prefetch.call_args_list],
            [f"{base}/{shell}", f"{base}/{engine}"],
        )

    def test_denial_failure_leaves_metadata_unchanged(self):
        self.write({"version": "0.7.3", "sources": {}})
        original = self.path.read_text()
        for failure in ("missing engine", "ABI", "checksum", "404", "architecture", "filename"):
            with self.subTest(failure=failure):
                packages = self.denial_database()
                hashes = ["sha256-" + "A" * 43 + "="] * 2
                if failure == "missing engine":
                    del packages["denial-flutter-engine"]
                elif failure == "ABI":
                    packages["denial-flutter-engine"]["PROVIDES"] = ["other=1"]
                elif failure == "checksum":
                    hashes[1] = "incorrect"
                elif failure == "404":
                    hashes[1] = RuntimeError("404")
                elif failure == "architecture":
                    packages["denial"]["ARCH"] = ["x86_64"]
                elif failure == "filename":
                    packages["denial"]["FILENAME"] = ["../bad"]
                with (
                    patch.object(updater, "fetch_arch_database", return_value=packages),
                    patch.object(updater, "prefetch_hash", side_effect=hashes),
                ):
                    with self.assertRaises(RuntimeError):
                        updater.prepare_update(self.root, "denial", self.denial_config())
                self.assertEqual(self.path.read_text(), original)

    def test_denial_packaging_revision_is_an_update(self):
        self.write({"version": "0.7.5", "sources": {}})
        with (
            patch.object(updater, "fetch_arch_database", return_value=self.denial_database()),
            patch.object(updater, "prefetch_hash", return_value="sha256-" + "A" * 43 + "="),
        ):
            initial = updater.prepare_update(self.root, "denial", self.denial_config())
        self.path.write_text(initial.text)
        for role in ("shell", "engine"):
            with self.subTest(role=role):
                packages = self.denial_database(
                    shell_version="0.7.5-3" if role == "shell" else "0.7.5-2",
                    engine_version="1:0.7.2-4" if role == "engine" else "1:0.7.2-3",
                )
                with (
                    patch.object(updater, "fetch_arch_database", return_value=packages),
                    patch.object(updater, "prefetch_hash", return_value="sha256-" + "A" * 43 + "="),
                ):
                    update = updater.prepare_update(self.root, "denial", self.denial_config())
                self.assertTrue(update.changed)
                self.assertEqual(update.old_version, update.new_version)
                before, after = json.loads(initial.text), json.loads(update.text)
                unchanged = "engine" if role == "shell" else "shell"
                self.assertEqual(before["sources"][unchanged], after["sources"][unchanged])
                self.assertNotEqual(before["sources"][role], after["sources"][role])

    def test_denial_rejects_downgrade(self):
        self.write({"version": "0.8.0", "sources": {}})
        with patch.object(updater, "fetch_arch_database", return_value=self.denial_database()):
            with self.assertRaisesRegex(RuntimeError, "downgrade"):
                updater.prepare_update(self.root, "denial", self.denial_config())

    def test_arch_repository_updates_unrelated_package(self):
        config = {
            "source": "arch-repository",
            "file": "source.json",
            "repository": "https://example.com/extra/os/x86_64/",
            "database": "extra.db",
            "package": "example-app",
            "architecture": "x86_64",
            "assets": {"x86_64-linux": "example-app"},
        }
        self.write({"version": "1.0.0", "sources": {}})
        record = {
            "NAME": ["example-app"],
            "VERSION": ["2:1.1.0-4"],
            "ARCH": ["x86_64"],
            "FILENAME": ["example-app-1.1.0-4-x86_64.pkg.tar.zst"],
            "SHA256SUM": ["00" * 32],
        }
        hash_value = "sha256-" + "A" * 43 + "="
        url = "https://example.com/extra/os/x86_64/example-app-1.1.0-4-x86_64.pkg.tar.zst"
        with (
            patch.object(updater, "fetch_arch_database", return_value={"example-app": record}) as database,
            patch.object(updater, "prefetch_hash", return_value=hash_value) as prefetch,
        ):
            update = updater.prepare_update(self.root, "example", config)
        database.assert_called_once_with("https://example.com/extra/os/x86_64/extra.db")
        prefetch.assert_called_once_with(url)
        self.assertEqual(update.tag, "2:1.1.0-4")
        self.assert_update(update, {
            "version": "1.1.0",
            "sources": {"x86_64-linux": {
                "asset": record["FILENAME"][0], "hash": hash_value, "url": url,
            }},
        })

        # Architecture-independent packages are valid for any target.
        record["ARCH"] = ["any"]
        with (
            patch.object(updater, "fetch_arch_database", return_value={"example-app": record}),
            patch.object(updater, "prefetch_hash", return_value=hash_value),
        ):
            self.assertFalse(updater.prepare_update(self.root, "example", config).changed)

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

    def test_stencil(self):
        self.write({"version": "0.9.60", "sources": {}})
        manifest = updater.load_manifest(updater.REPO_ROOT / "updates.yml")
        config = {**manifest["tern"], "file": "source.json"}
        hash_value = "sha256-" + "A" * 43 + "="

        def fake_fetch(url):
            if "linux-x86_64" in url:
                return {
                    "build": {"version": "1.0.0", "channel": "stable"},
                    "file": {
                        "name": "Tern-1.0.0-linux-x86_64.tar.gz",
                        "sha256": "00" * 32,
                    },
                    "download": "https://dl.stencil.so/builds/tern/1/Tern-1.0.0-linux-x86_64.tar.gz",
                }
            return {
                "build": {"version": "1.0.0", "channel": "stable"},
                "file": {
                    "name": "Tern-1.0.0-linux-arm64.tar.gz",
                    "sha256": "00" * 32,
                },
                "download": "https://dl.stencil.so/builds/tern/1/Tern-1.0.0-linux-arm64.tar.gz",
            }

        with (
            patch.object(updater, "fetch_stencil_latest", side_effect=fake_fetch),
            patch.object(updater, "prefetch_hash", return_value=hash_value),
        ):
            update = updater.prepare_update(self.root, "tern", config)
        self.assert_update(
            update,
            {
                "version": "1.0.0",
                "sources": {
                    "x86_64-linux": {
                        "asset": "Tern-1.0.0-linux-x86_64.tar.gz",
                        "hash": hash_value,
                        "url": "https://dl.stencil.so/builds/tern/1/Tern-1.0.0-linux-x86_64.tar.gz",
                    },
                    "aarch64-linux": {
                        "asset": "Tern-1.0.0-linux-arm64.tar.gz",
                        "hash": hash_value,
                        "url": "https://dl.stencil.so/builds/tern/1/Tern-1.0.0-linux-arm64.tar.gz",
                    },
                },
            },
        )


if __name__ == "__main__":
    unittest.main()
