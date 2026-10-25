"""Custom run: validation, the ClampSnap mechanism, and the HTTP gate."""
import contextlib, io, json, os, shutil, sys, tempfile, unittest, urllib.error, urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import custom  # noqa: E402

BASE = dict(epsilon=1.0, sensitivity=1.0, lower=-800.0, upper=800.0, f_d=0.0, f_dprime=1.0)
HAVE_MAKE = shutil.which("make") is not None and shutil.which("python3") is not None


def run(**over):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        custom.run({**BASE, **over}, gcc=os.environ.get("GCC"))
    evs = [json.loads(l) for l in buf.getvalue().splitlines()]
    return next(e for e in evs if e["type"] in ("result", "error"))


class Validate(unittest.TestCase):
    def test_refuses_non_neighbours(self):
        with self.assertRaisesRegex(ValueError, "neighbouring"):
            custom.validate({**BASE, "f_dprime": 5.0})

    def test_refuses_nonfinite_and_bad_choices(self):
        for bad in ({"epsilon": float("nan")}, {"epsilon": 0}, {"lower": 900.0}, {"mechanism": "x"}, {"opt": "-O9"},
                    {"contract": "; rm -rf"}, {"f_d": True}):
            with self.assertRaises(ValueError, msg=str(bad)):
                custom.validate({**BASE, **bad})

    def test_clamp_caps_B_only_when_needed(self):
        p = custom.validate({**BASE, "mechanism": "clamp"})
        self.assertEqual(custom.effective_B(p)[0], 300.0)
        p = custom.validate({**BASE, "mechanism": "clamp", "lower": -50.0, "upper": 50.0})
        self.assertEqual(custom.effective_B(p), (50.0, None))
        p = custom.validate({**BASE, "mechanism": "zivsnap"})
        self.assertEqual(custom.effective_B(p), (800.0, None))


@unittest.skipUnless(HAVE_MAKE, "needs make")
class Measured(unittest.TestCase):
    def test_support_mismatch_is_infinite_and_clamp_fixes_it(self):
        ref = run(mechanism="reference")
        self.assertTrue(ref["measured"] and ref["infinite"] and ref["holes"] > 0)   # negative control
        cl = run(mechanism="clamp")
        self.assertFalse(cl["infinite"])
        self.assertEqual(cl["holes"], 0)
        self.assertLessEqual(cl["epsilon_realized"], cl["theorem1_bound"] * (1 + 1e-9))

    def test_in_range_matches_requested_epsilon(self):
        r = run(epsilon=0.1, lower=-100.0, upper=100.0, mechanism="zivsnap")
        self.assertAlmostEqual(r["epsilon_realized"], 0.1, places=9)

    def test_huge_B_is_reported_not_run(self):
        r = run(lower=-1e6, upper=1e6, mechanism="reference")
        self.assertFalse(r["measured"])
        self.assertIn("clamp", r["reason"])
        self.assertTrue(run(lower=-1e6, upper=1e6, mechanism="clamp")["measured"])

    def test_leaves_no_temporary_directory(self):
        """Each run builds into a fresh temp directory and deletes it. On Windows a DLL cannot be deleted while
        it is loaded, so without unloading it first every run left a directory and a DLL behind."""
        tmp = Path(tempfile.gettempdir())
        before = set(tmp.glob("fma-custom-*"))
        r = run(epsilon=0.1, lower=-100.0, upper=100.0, mechanism="zivsnap")
        self.assertTrue(r["measured"])
        self.assertEqual(set(tmp.glob("fma-custom-*")) - before, set())

    def test_fast_math_is_flagged(self):
        r = run(lower=-8.0, upper=8.0, fast_math=True)
        self.assertIn("FAST_MATH", [f["code"] for f in r["findings"]])


class Gate(unittest.TestCase):
    def test_custom_endpoint_needs_the_token(self):
        try:
            urllib.request.urlopen("http://127.0.0.1:8777/graph.json", timeout=2)
        except OSError:
            self.skipTest("server not running")
        req = urllib.request.Request("http://127.0.0.1:8777/custom", data=b"{}", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as c:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(c.exception.code, 403)


if __name__ == "__main__":
    unittest.main()
