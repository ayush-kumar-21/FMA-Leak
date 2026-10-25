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


class PhaseLinks(unittest.TestCase):
    def test_every_phase_with_evidence_docs_has_them_linked(self):
        """PLAN.md's Phase 6 cites docs/70-74 as its evidence; the graph had no Phase 6 entries, so its node
        showed no documents. Every phase that has docs must get them, and every mapped doc must exist."""
        import graph
        g = graph.build()
        linked = {(l["source"], l["target"]) for l in g["links"] if l["why"] == "documents"}
        for n in (70, 71, 72, 73, 74):
            doc = next(ROOT.glob("docs/%d-*.md" % n)).relative_to(ROOT).as_posix()
            self.assertIn((doc, "phase:6"), linked, doc)
        phases = {int(i) for i in re.findall(r"^## Phase (\d)", (ROOT / "PLAN.md").read_text(encoding="utf-8"), re.M)}
        self.assertEqual(phases - {p for _, p in ((a, int(b[6:])) for a, b in linked)}, set())
        for prefix in graph.PHASE_OF:
            self.assertTrue(list(ROOT.glob("docs/%s-*.md" % prefix)), "docs/%s-*.md does not exist" % prefix)


if __name__ == "__main__":
    unittest.main()
