import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location(
    "prune_releases", Path(__file__).resolve().parents[1] / "prune-releases.py"
)
prune = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prune)


def release(tag, day, draft=False):
    return {
        "tag_name": tag,
        "id": day,
        "draft": draft,
        "published_at": f"2026-12-{day:02d}T00:00:00Z",
    }


class RetentionTests(unittest.TestCase):
    def test_per_family_and_pinned(self):
        releases = [
            release("app-v1", 1),
            release("app-v2", 2),
            release("app-v3", 3),
            release("app-v4", 4),
            release("other-v1", 1),
            release("other-v2", 2),
            release("other-v3", 3),
            release("app-v5", 5, draft=True),
            release("unknown-v1", 1),
            release("app-vexperimental", 6),
        ]
        kept, deleted = prune.retention_plan(
            releases, {"app-v": "app-v1", "other-v": "other-v3"}
        )
        self.assertEqual(
            {r["tag_name"] for r in kept},
            {"app-v1", "app-v3", "app-v4", "other-v2", "other-v3"},
        )
        self.assertEqual({r["tag_name"] for r in deleted}, {"app-v2", "other-v1"})

    def test_less_than_two(self):
        kept, deleted = prune.retention_plan(
            [release("app-v1", 1)], {"app-v": "app-v1"}
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(deleted, [])

    def test_orphan_tags(self):
        tags = {
            "app-v1.0",
            "app-v2.0",
            "app-v3.0",
            "app-v4.0",
            "app-v5.0",
            "unknown-v1.0",
            "app-vexperimental",
        }
        releases = [
            release("app-v3.0", 3),
            release("app-v4.0", 4),
            release("app-v5.0", 5, draft=True),
        ]
        self.assertEqual(
            prune.orphan_tags(tags, releases, {"app-v": "app-v1.0"}), ["app-v2.0"]
        )


if __name__ == "__main__":
    unittest.main()
