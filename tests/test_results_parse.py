"""The Detailed results tab reads each target's printed output. This runs the page's own parser (extracted
from tools/graph.html) under node on real captured outputs in tests/fixtures/, so a change to the output
format, or to the parser, shows up here and not as a silently empty chart.

Two of these cases are regressions found by running the parser on real output: indented benchmark rows, and a
table header being mistaken for assembly."""
import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "tests" / "fixtures"

DRIVER = """
const esc=x=>x;
%s
const fs=require('fs');const out={};
for(const t of process.argv.slice(2)){
  const lines=fs.readFileSync(process.env.FIX+'/out_'+t+'.txt','utf8').split(String.fromCharCode(10));
  out[t]=parseRun(lines);
}
console.log(JSON.stringify(out));
"""


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class ParseRun(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        html = (ROOT / "tools" / "graph.html").read_text(encoding="utf-8")
        js = html[html.index("const RES={}"):html.index("const CCOL=")]
        drv = ROOT / ".build" / "parse_driver.js"
        drv.parent.mkdir(exist_ok=True)
        drv.write_text(DRIVER % js, encoding="utf-8")
        targets = ["probe", "matrix", "check", "bench", "certified", "test", "oracle", "signed", "unknown"]
        r = subprocess.run(["node", str(drv)] + targets, capture_output=True, text=True, encoding="utf-8",
                           env={**os.environ, "FIX": str(FIX)})
        assert r.returncode == 0, r.stderr
        cls.out = json.loads(r.stdout)

    def v(self, target, id):
        return {m["id"]: m for m in self.out[target]["m"]}.get(id)

    def test_probe_reads_the_experiments(self):
        f2, f3 = self.v("probe", "f2"), self.v("probe", "f3out")
        self.assertEqual((f2["value"], f2["total"]), (149825, 1000000))
        self.assertEqual((f3["value"], f3["total"]), (0, 4000000))
        self.assertEqual(self.v("probe", "asm_on")["value"], 2)      # fused instructions in the default build
        self.assertEqual(self.v("probe", "asm_off")["value"], 0)     # and none with fusing off
        self.assertEqual([r["v"] for r in self.out["probe"]["T"]["f5"]], ["A", "B", "C"])

    def test_matrix_reads_every_optimisation_level(self):
        rows = self.out["matrix"]["T"]["matrix"]
        self.assertEqual([r["opt"] for r in rows], ["-O0", "-O1", "-O2", "-O3", "-Ofast"])
        self.assertEqual([r["fused"] for r in rows], [False, False, True, True, True])
        self.assertEqual(self.v("matrix", "mx_lowest")["value"], "-O2")

    def test_benchmark_rows_with_leading_indentation_are_read(self):
        """Regression: the rows are indented, and the first version of the pattern required a word at column 0."""
        ids = {m["id"] for m in self.out["bench"]["m"]}
        self.assertTrue({"b_ref", "b_naive", "b_same", "b_zs", "b_exact"} <= ids)
        self.assertGreater(self.v("bench", "b_ref")["value"], 50 * self.v("bench", "b_zs")["value"])

    def test_a_table_header_is_not_mistaken_for_assembly(self):
        """Regression: the privacy-loss table header was read as the 'fusing off' assembly line."""
        self.assertIsNone(self.v("certified", "asm_off"))
        self.assertEqual(len(self.out["certified"]["T"]["eta"]), 5)

    def test_the_privacy_loss_table_keeps_its_columns(self):
        r = self.out["certified"]["T"]["eta"][0]
        self.assertEqual((r["B"], r["lam"], r["ref"], r["zs"], r["claim"]), (100, 10, 13.2, 1.3, 122))

    def test_certified_counts_its_checks(self):
        self.assertEqual(self.v("certified", "ex_r")["value"], 0)
        self.assertGreater(self.v("certified", "ex_b")["value"], 1000)
        self.assertEqual(self.v("certified", "tests")["value"], 14)

    def test_unit_tests_and_the_checker(self):
        self.assertEqual(self.v("test", "checks")["value"], 347)
        self.assertEqual(self.v("test", "check_fail")["value"], 0)
        self.assertEqual(self.v("check", "fatal")["value"], 0)
        self.assertEqual(self.v("oracle", "tests")["value"], 45)

    def test_signed_error_reads_all_three_counts_including_the_zero(self):
        """Regression: 'unfused strictly closer: 0 ( 0.00%)' has a space after the bracket and was silently dropped.
        That zero is the most important number in the project."""
        f, u, i = (self.v("signed", k) for k in ("se_f", "se_u", "se_i"))
        self.assertEqual((f["value"], u["value"], i["value"]), (29933, 0, 170067))
        self.assertEqual(f["total"], 200000)

    def test_lines_no_rule_understands_are_still_read(self):
        ids = {m["id"] for m in self.out["unknown"]["m"]}
        self.assertIn("g_frobnicator_speed", ids)
        self.assertIn("g_widgets_processed", ids)
        self.assertNotIn("g_b_800_lambda", ids)           # a parameter header is not a measurement
        w = self.v("unknown", "g_widgets_processed")
        self.assertEqual((w["value"], w["total"]), (40, 50))

    def test_every_value_says_what_it_is(self):
        for t, r in self.out.items():
            for m in r["m"]:
                self.assertTrue(m["desc"] and m["label"], "%s/%s" % (t, m["id"]))


if __name__ == "__main__":
    unittest.main()
