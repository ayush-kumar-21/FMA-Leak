"""The UI's run options must be real Makefile targets, and each must be fully described."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from targets import TARGET_INFO  # noqa: E402

FIELDS = ("group", "title", "what", "does", "look_for", "cost")


class RunOptions(unittest.TestCase):
    def test_every_option_is_a_makefile_target(self):
        make = (ROOT / "Makefile").read_text(encoding="utf-8")
        real = set(re.findall(r"^([A-Za-z0-9_-]+):", make, re.M))
        self.assertEqual([t for t in TARGET_INFO if t not in real], [])

    def test_every_option_is_described(self):
        for name, info in TARGET_INFO.items():
            for f in FIELDS:
                self.assertTrue(info.get(f), "%s is missing %s" % (name, f))
            self.assertIsInstance(info["does"], list)
            self.assertIn(info["cost"], ("seconds", "under a minute", "minutes"))

    def test_graph_whitelist_is_exactly_the_described_options(self):
        import graph
        self.assertEqual(graph.TARGETS, list(TARGET_INFO))


if __name__ == "__main__":
    unittest.main()
