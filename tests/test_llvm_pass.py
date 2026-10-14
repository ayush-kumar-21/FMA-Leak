"""The dp-bound LLVM pass: one source file per row of its verdict table (tests/llvm/*.c), each declaring
its flags and the verdict it must produce, plus a negative control for every unsafe row.

    // FLAGS: -O2 -ffast-math
    // EXPECT: error:reassociation        a report of that kind whose reason starts with that word
    // EXPECT: clean                      no dp-bound report at all
    // EXPECT-NOT: error                  no report of that kind

An `error:` expectation also requires the compile to fail; otherwise it must succeed.
Build the plugin first: make llvmcheck."""
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CLANG = os.environ.get("CLANG", "clang")
PLUGIN = next((p for p in (ROOT / ".build").glob("dpbound.*") if p.suffix in (".dll", ".so", ".dylib")), None)
LINE = re.compile(r"^dp-bound (note|warn|error) \[tag (\d+) in ([^\]]+)\]: ([a-z-]+)", re.M)


def compile_with_pass(src, flags, extra=()):
    cmd = [CLANG, "-c", "-DDP_CHECK", "-I", str(ROOT / "src"), f"-fpass-plugin={PLUGIN}", *flags.split(), *extra,
           str(src), "-o", os.devnull if os.name != "nt" else "NUL"]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return r.returncode, [(k, name) for k, _, _, name in LINE.findall(r.stderr)], r.stderr


@unittest.skipUnless(PLUGIN and shutil.which(CLANG), "run `make llvmcheck` first (needs clang and llvm-config)")
class Verdicts(unittest.TestCase):
    def test_every_case_file_gets_its_declared_verdict(self):
        cases = sorted((ROOT / "tests" / "llvm").glob("*.c"))
        self.assertGreaterEqual(len(cases), 10)
        for src in cases:
            text = src.read_text(encoding="utf-8")
            flags = re.search(r"^// FLAGS:\s*(.*)$", text, re.M).group(1)
            want = re.findall(r"^// EXPECT:\s*(\S+)", text, re.M)
            nots = re.findall(r"^// EXPECT-NOT:\s*(\S+)", text, re.M)
            with self.subTest(case=src.name):
                rc, got, err = compile_with_pass(src, flags)
                if want == ["clean"]:
                    self.assertEqual(got, [], err)
                    self.assertEqual(rc, 0, err)
                    continue
                for w in want:
                    kind, name = w.split(":")
                    self.assertIn((kind, name), got, err)
                for n in nots:
                    self.assertNotIn(n, [k for k, _ in got], err)
                self.assertEqual(rc != 0, any(w.startswith("error:") for w in want), err)

    def test_the_tag_is_removed_so_the_program_needs_no_extra_symbol(self):
        for flags in ("-O0", "-O2"):
            r = subprocess.run([CLANG, "-S", "-DDP_CHECK", "-I", str(ROOT / "src"), f"-fpass-plugin={PLUGIN}", *flags.split(),
                                str(ROOT / "tests" / "llvm" / "reference_snap_pre.c"), "-o", "-"],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("__dp_bound", r.stdout, flags)

    def test_a_plain_o2_build_of_the_mechanism_has_no_errors(self):
        rc, got, err = compile_with_pass(ROOT / "src" / "snapping.c", "-O2")
        self.assertEqual(rc, 0, err)
        self.assertNotIn("error", [k for k, _ in got])
        self.assertIn(("note", "contraction"), got)

    def test_fast_math_on_the_mechanism_is_an_error(self):
        rc, got, err = compile_with_pass(ROOT / "src" / "snapping.c", "-O2 -ffast-math")
        self.assertNotEqual(rc, 0)
        self.assertIn(("error", "reassociation"), got)

    def test_the_default_build_is_untouched_by_the_tags(self):
        """Without -DDP_CHECK the macros are the identity: byte-identical assembly to the untagged source."""
        def asm(path):
            return subprocess.run([CLANG, "-S", "-O2", "-I", str(ROOT / "src"), str(path), "-o", "-"],
                                  capture_output=True, text=True, timeout=120).stdout
        src = (ROOT / "src" / "snapping.c").read_text(encoding="utf-8")
        untagged = re.sub(r"DP_BOUND_OPS\((.*), 3\)", r"(\1)", src)
        untagged = untagged.replace("DP_BOUND(f)", "f")
        self.assertNotEqual(src, untagged)
        tmp = ROOT / ".build" / "untagged.c"
        tmp.write_text(untagged, encoding="utf-8")
        a, b = asm(ROOT / "src" / "snapping.c"), asm(tmp)
        strip = lambda t: "\n".join(l for l in t.splitlines() if not l.strip().startswith((".file", ".ident", ".def", ".cv")) )
        self.assertEqual(strip(a).replace("untagged.c", "snapping.c"), strip(b).replace("untagged.c", "snapping.c"))


if __name__ == "__main__":
    unittest.main()
