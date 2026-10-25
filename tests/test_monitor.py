"""Execution monitor (tools/monitor.py): markers, command analysis, the compiler-design reading of flags, source
symbols, make variables, the event stream, exact values, codegen and symbol views, and the HTTP endpoints.

The live classes check the monitor against the real thing: its contraction predictions against what clang and GCC
actually emit, its event stream against a real traced make, and its binary probe against the built libraries."""
import json, math, os, platform, random, shutil, subprocess, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from fractions import Fraction as F
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import monitor as M  # noqa: E402
import plat  # noqa: E402

GCC_ = lambda cc: "gcc"
CLANG_ = lambda cc: "clang"


class Markers(unittest.TestCase):
    def test_begin_and_end(self):
        b = M.parse_marker("@@MON@@\tB\t4711\t2\tlibpair\t/d/Projects/x\tgcc -O2 -c a.c\n")
        self.assertEqual(b, {"m": "B", "pid": "4711", "level": 2, "target": "libpair", "cwd": "/d/Projects/x", "cmd": "gcc -O2 -c a.c"})
        self.assertEqual(M.parse_marker("@@MON@@\tE\t4711\t2\r\n"), {"m": "E", "pid": "4711", "rc": 2})

    def test_shell_function_has_an_empty_target(self):
        self.assertEqual(M.parse_marker("@@MON@@\tB\t1\t0\t\t/x\tuname -s")["target"], "")

    def test_ordinary_and_malformed_lines_are_not_markers(self):
        for line in ("Ran 3 tests in 0.1s", "@@MON@@\tB\t1", "@@MON@@\tX\t1\t2", "@@TRACE@@ gcc", " @@MON@@\tE\t1\t0"):
            self.assertIsNone(M.parse_marker(line), line)


class Paths(unittest.TestCase):
    def test_rel_understands_every_spelling_of_the_root(self):
        root = Path("D:/Projects/FMA")
        self.assertEqual(M.rel("D:/Projects/FMA", root), ".")
        self.assertEqual(M.rel("/d/Projects/FMA/experiments/00_probe", root), "experiments/00_probe")
        self.assertEqual(M.rel("D:\\Projects\\FMA\\src", root), "src")
        self.assertEqual(M.rel("/elsewhere/x", root), "/elsewhere/x")

    def test_native_path_converts_msys_paths_on_windows_only(self):
        with mock.patch.object(M.os, "name", "nt"):
            self.assertEqual(M.native_path("/d/Projects/x"), "D:/Projects/x")
            self.assertEqual(M.native_path("/c"), "C:/")
        with mock.patch.object(M.os, "name", "posix"):
            self.assertEqual(M.native_path("/d/Projects/x"), "/d/Projects/x")


class SplitCommands(unittest.TestCase):
    def test_operators_outside_quotes_and_substitutions(self):
        self.assertEqual(M.split_commands("a && b || c; d | e"), ["a", "b", "c", "d", "e"])
        self.assertEqual(M.split_commands("echo 'x; y' && printf \"a|b\""), ["echo 'x; y'", "printf \"a|b\""])
        self.assertEqual(M.split_commands("x=$(echo a; echo b) && c"), ["x=$(echo a; echo b)", "c"])
        self.assertEqual(M.split_commands("echo $(uname -s)"), ["echo $(uname -s)"])
        self.assertEqual(M.split_commands("for f in a b; do gcc -c $f; done"), ["for f in a b", "gcc -c $f"])
        self.assertEqual(M.split_commands("(cd sub && make all) || echo no"), ["cd sub", "make all", "echo no"])
        self.assertEqual(M.split_commands("echo $(a $(b; c)) ; d"), ["echo $(a $(b; c))", "d"])

    def test_redirections_are_not_operators(self):
        self.assertEqual(M.split_commands("python -m unittest -q 2>&1 | tail -3"), ["python -m unittest -q 2>&1", "tail -3"])

    def test_control_keywords_and_groups_are_dropped(self):
        parts = M.split_commands('if command -v llvm-config >/dev/null 2>&1; then clang++ a.cpp -o b; else echo "skipped"; fi')
        self.assertEqual(parts, ["command -v llvm-config >/dev/null 2>&1", "clang++ a.cpp -o b", 'echo "skipped"'])
        parts = M.split_commands('{ [ "$P" -gt 0 ] && [ "$C" -gt 0 ]; } || { echo FAIL; exit 1; }')
        self.assertEqual(parts, ['[ "$P" -gt 0 ]', '[ "$C" -gt 0 ]', "echo FAIL", "exit 1"])

    def test_env_prefix_and_redirect_targets(self):
        env, reads, writes, rest = M._strip_env_and_redirects(M.tokenize("CLANG=clang X=1 prog a >out.txt 2>/dev/null < in.txt"))
        self.assertEqual((env, reads, writes, rest), ({"CLANG": "clang", "X": "1"}, ["in.txt"], ["out.txt"], ["prog", "a"]))

    def test_a_quoted_comparison_is_not_a_redirect(self):
        """shlex removes the quotes from '>=3.13'; it is still an argument, not `> =3.13`."""
        a = M.analyze("uv run --python '>=3.13' experiments/00_probe/signed_error.py")
        self.assertEqual((a["kind"], a["parts"][0]["script"]), ("script", "experiments/00_probe/signed_error.py"))


class Compile(unittest.TestCase):
    def comp(self, cmd, fam=GCC_, cwd=None):
        a = M.analyze(cmd, cwd, family_of=fam)
        self.assertEqual(a["kind"], "compile", cmd)
        return a["parts"][0]

    def active(self, p):
        return [s["id"] for s in p["stages"] if s["active"]]

    def test_stages_follow_the_stop_flag(self):
        self.assertEqual(self.active(self.comp("gcc -E a.c")), ["preprocess"])
        self.assertEqual(self.active(self.comp("gcc -S a.c -o a.s"))[-1], "codegen")
        self.assertEqual(self.active(self.comp("clang -S -emit-llvm a.c", CLANG_))[-1], "ir")
        self.assertEqual(self.active(self.comp("gcc -c a.c"))[-1], "assemble")
        self.assertEqual(self.active(self.comp("gcc a.c -o a")), M.STAGE_IDS)
        self.assertEqual(self.active(self.comp("gcc -shared a.o b.o -o x.so -lm")), ["link"])
        self.assertEqual(self.active(self.comp("gcc -c x.S")), ["preprocess", "assemble"])

    def test_inputs_outputs_defines_and_libraries(self):
        p = self.comp("gcc -O2 -D LN_MODE=1 -DSNAP_INJECT_Y_ULPS=-1 -DFLAG -Isrc -fPIC -shared src/snapping.c -o .build/x.so -L/opt/lib -lmpfr -lgmp -lm")
        self.assertEqual(p["sources"], ["src/snapping.c"])
        self.assertEqual(p["output"], ".build/x.so")
        self.assertEqual(p["defines"], {"LN_MODE": "1", "SNAP_INJECT_Y_ULPS": "-1", "FLAG": "1"})
        self.assertEqual(p["libs"], ["mpfr", "gmp", "m"])
        self.assertEqual(p["title"], "Compile + link: snapping.c -> x.so")
        concepts = {f["flag"]: f["concept"] for f in p["flags"]}
        self.assertEqual(concepts["-DLN_MODE=1"], "Macro definition")
        self.assertEqual(concepts["-lmpfr"], "Symbol resolution")
        self.assertEqual(concepts["-fPIC"], "Position-independent code")
        self.assertIn("double rounding", next(f["meaning"] for f in p["flags"] if f["flag"] == "-DLN_MODE=1"))

    def test_default_output_names(self):
        self.assertEqual(self.comp("gcc -c src/a.c")["output"], "a.o")
        self.assertEqual(self.comp("gcc -S a.c")["output"], "a.s")

    def test_compound_recipe_counts_every_compile(self):
        a = M.analyze("gcc -O2 -S snap.c -o d.s && gcc -O2 -ffp-contract=off -S snap.c -o o.s", family_of=GCC_)
        self.assertEqual([p["kind"] for p in a["parts"]], ["compile", "compile"])
        self.assertTrue(a["title"].endswith("(+1 more)"))
        self.assertEqual([p["fp"]["contract"] for p in a["parts"]], ["fast", "off"])

    def test_compiler_names(self):
        for cc in ("gcc", "gcc-16", "x86_64-w64-mingw32-gcc", "clang", "clang++", "cc", "C:/msys64/mingw64/bin/gcc.exe", "/usr/bin/clang-19"):
            self.assertEqual(M.analyze(cc + " -c a.c", family_of=GCC_)["kind"], "compile", cc)
        for not_cc in ("gccgo-helper x", "ccache-stats", "occ a.c"):
            self.assertNotEqual(M.analyze(not_cc, family_of=GCC_)["kind"], "compile", not_cc)


class Prediction(unittest.TestCase):
    """The table in docs/11-ledger.md, as the monitor encodes it."""

    def fused(self, fam, *flags, host="x86_64"):
        return M.fp_semantics(fam, list(flags), host=host)["fused"]

    def test_baseline_x86_never_fuses(self):
        for fam in ("gcc", "clang"):
            for o in ("-O0", "-O1", "-O2", "-O3", "-Ofast"):
                self.assertIs(self.fused(fam, o), False, (fam, o))

    def test_gcc_fuses_from_O2_and_clang_from_O0(self):
        v3 = "-march=x86-64-v3"
        self.assertEqual([self.fused("gcc", o, v3) for o in ("-O0", "-O1", "-O2", "-O3", "-Ofast")], [False, False, True, True, True])
        self.assertEqual([self.fused("clang", o, v3) for o in ("-O0", "-O1", "-O2", "-O3", "-Ofast")], [True] * 5)

    def test_contraction_off_and_x87(self):
        self.assertIs(self.fused("clang", "-O2", "-march=x86-64-v3", "-ffp-contract=off"), False)
        self.assertIs(self.fused("gcc", "-O2", "-march=x86-64-v3", "-mfpmath=387"), False)
        self.assertIs(self.fused("gcc", "-O2", "-march=x86-64-v3", "-ffp-contract=off", "-ffp-contract=fast"), True)   # last wins

    def test_iso_c_mode_turns_gcc_contraction_off(self):
        fp = M.fp_semantics("gcc", ["-O2", "-march=x86-64-v3", "-std=c11"], host="x86_64")
        self.assertEqual((fp["contract"], fp["fused"]), ("off", False))
        self.assertIs(self.fused("gcc", "-O2", "-march=x86-64-v3", "-std=gnu11"), True)

    def test_fast_math_makes_clang_contraction_fast(self):
        fp = M.fp_semantics("clang", ["-O2", "-ffast-math"], host="x86_64")
        self.assertEqual((fp["contract"], fp["fast_math"]), ("fast", True))

    def test_arm_has_fma_in_the_base_isa_and_native_is_unknown(self):
        self.assertIs(self.fused("clang", "-O2", host="arm64"), True)
        self.assertIsNone(self.fused("gcc", "-O2", "-march=native"))
        self.assertIs(self.fused("gcc", "-O2", "-mfma"), True)
        self.assertIs(self.fused("gcc", "-O2", "-march=x86-64-v3", "-mno-fma"), False)

    def test_unknown_compiler_is_undetermined(self):
        self.assertIsNone(self.fused("unknown", "-O2", "-march=x86-64-v3"))

    def test_verdicts_quote_the_project(self):
        lv = lambda flags, defines={}: [(v["level"], v["ref"]) for v in M.fp_verdicts(M.fp_semantics("gcc", flags, host="x86_64"), defines)]
        self.assertEqual(lv(["-O2", "-march=x86-64-v3"]), [("safe", "docs/12-refutation-and-pivot.md")])
        self.assertIn(("unsafe", "docs/30-criterion-validation.md"), lv(["-O2", "-ffast-math"]))
        self.assertIn(("note", "docs/30-criterion-validation.md"), lv(["-O2", "-mfpmath=387"]))
        self.assertIn(("unsafe", "docs/30-criterion-validation.md"), lv(["-O2"], {"LN_MODE": "2"}))
        self.assertIn(("note", "docs/60-certified-snapping.md"), lv(["-O2"], {"SNAP_INJECT_LOG_ULPS": "8"}))
        self.assertEqual(lv(["-O2"], {"SNAP_INJECT_LOG_ULPS": "0"}), [])


class OtherCommands(unittest.TestCase):
    def kind(self, cmd):
        return M.analyze(cmd, str(ROOT), family_of=GCC_)

    def test_kinds(self):
        cases = {
            "python -m unittest discover -s tests -p 'test_measure.py' -q 2>&1 | tail -3": "tests",
            "python tools/dp-fp-check --asm .build/check.s --source src/snapping.c --epsilon 0.1": "checker",
            "python tools/oracle/laplace_report.py | head -3": "script",
            "/usr/bin/make -C experiments/00_probe all GCC=gcc ARCH=-march=x86-64-v3": "submake",
            ".build/test_snapping.exe": "run",
            "./a.out": "run",
            "sh tools/matrix.sh gcc .build": "script",
            "rm -rf .build": "clean",
            "mkdir -p .build": "fs",
            "echo \"== Phase 1 ==\"": "print",
            "uname -m": "query",
            "awk 'NR==FNR{a[FNR]=$1;next}' a b": "text",
            "": "other",
            "unbalanced 'quote": "other",
        }
        for cmd, want in cases.items():
            self.assertEqual(self.kind(cmd)["kind"], want, cmd)

    def test_tests_list_the_real_files(self):
        p = self.kind("python -m unittest discover -s tests -p 'test_monitor.py' -v")["parts"][0]
        self.assertEqual((p["dir"], p["files"]), ("tests", ["test_monitor.py"]))
        many = self.kind("python -m unittest discover -s tests -p 'test_*.py' -v")["parts"][0]
        self.assertGreater(len(many["files"]), 20)

    def test_submake_reads_dir_targets_and_overrides(self):
        p = self.kind("make -C experiments/00_probe all GCC=gcc ARCH=-march=x86-64-v3")["parts"][0]
        self.assertEqual((p["dir"], p["targets"], p["overrides"]), ("experiments/00_probe", ["all"], ["GCC=gcc", "ARCH=-march=x86-64-v3"]))

    def test_scripts_are_described_from_their_docstrings(self):
        p = self.kind("python experiments/00_probe/signed_error.py")["parts"][0]
        self.assertIn("FUSED", p["desc"])

    def test_analyze_never_raises(self):
        with mock.patch.object(M, "analyze_part", side_effect=RuntimeError("boom")):
            a = M.analyze("gcc -c a.c")
        self.assertEqual((a["kind"], a["parts"]), ("other", []))
        self.assertIn("boom", a["error"])


class SourceSymbols(unittest.TestCase):
    SRC = ROOT / "src" / "snapping.c"

    def test_ln_mode_selects_the_branch_that_is_compiled(self):
        for mode, line_text in (("0", "#else"), ("1", "#elif LN_MODE == 1"), ("2", "#if LN_MODE == 2")):
            s = M.source_symbols(self.SRC, {"LN_MODE": mode} if mode != "0" else {})
            active = [c["directive"] for c in s["conditionals"] if c["active"] and "LN_MODE" in c["directive"] or
                      (c["active"] and c["directive"] == "#else")]
            self.assertIn(line_text, active, mode)
            lm = next(m for m in s["macros"] if m["name"] == "LN_MODE")
            self.assertEqual((lm["value"], lm["effective"], lm["overridden"]), ("0", mode, mode != "0"))

    def test_functions_linkage_and_contraction_candidates(self):
        s = M.source_symbols(self.SRC)
        names = {f["name"]: f["static"] for f in s["functions"]}
        self.assertFalse(names["snap_pre"])
        self.assertTrue(names["clamp_b"])
        self.assertTrue(names["snap_exact"])
        self.assertNotIn("if", names)
        for multi_line_or_one_line in ("snap_sum", "snap_mechanism_fast", "snap_mechanism_zs", "ln_fast"):
            self.assertIn(multi_line_or_one_line, names)
        self.assertEqual(len(names), 18)
        zs = next(f for f in s["functions"] if f["name"] == "snap_mechanism_zs")
        self.assertIn("int *exact", zs["signature"])
        self.assertGreater(zs["end"], zs["line"] + 10)
        pre = [x for x in s["fp_exprs"] if x["function"] == "snap_pre"]
        self.assertEqual(len(pre), 1)
        self.assertIn("cf + sl * ln_cr(U)", pre[0]["text"])

    def test_inactive_branches_hide_their_functions(self):
        lap = ROOT / "src" / "laplace.c"
        self.assertNotIn("cr_log", [f["name"] for f in M.source_symbols(lap)["functions"]])
        self.assertIn("cr_log", [f["name"] for f in M.source_symbols(lap, {"LAP_MODE": "1"})["functions"]])

    def test_preprocessor_expressions(self):
        src = "\n".join([
            "#define A 2", "#if defined(A) && A > 1", "int yes1(void){", "  return 1;", "}", "#endif",
            "#ifdef B", "int no1(void){ return 0; }", "#if 1", "int no2(void){", "}", "#endif", "#else",
            "int yes2(void)", "{", "  double r = x * y + z;", "  return r;", "}", "#endif",
            "#if !defined(C) || C == 3", "static int yes3(int q){ return q; }", "#endif",
            "/* int commented(void){ } */", 'const char *s = "int fake(void){";'])
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "t.c"
            p.write_text(src, encoding="utf-8")
            s = M.source_symbols(p)
            self.assertEqual([f["name"] for f in s["functions"]], ["yes1", "yes2", "yes3"])
            self.assertEqual([x["function"] for x in s["fp_exprs"]], ["yes2"])
            self.assertEqual([f["name"] for f in M.source_symbols(p, {"B": "1"})["functions"]], ["yes1", "no1", "no2", "yes3"])
            self.assertEqual([f["name"] for f in M.source_symbols(p, {"C": "4"})["functions"]], ["yes1", "yes2"])

    def test_unreadable_file(self):
        self.assertIn("error", M.source_symbols(ROOT / "no-such-file.c"))


class MakeVariables(unittest.TestCase):
    DB = "\n".join([
        "# default", "CC = cc", "# environment", "HOME = /home/me",
        "# makefile (from 'Makefile', line 9)", "OUT ?= .build",
        "# makefile (from 'Makefile', line 47)", "CF := -O2 -Wall -Isrc   ",
        "# command line", "GCC = clang",
        "# makefile (from 'Makefile', line 103)", "ZS = $(GCC) $(ORACLE_CF) $(BREW_CF) -shared $(CC) ${OUT}",
        "# makefile (from 'Makefile', line 57)", "ORACLE_CF = -O2 -march=x86-64-v3",
        "# makefile (from 'Makefile', line 119)", "SIGNED_RUN = $(if $(shell command -v uv),uv run,$(PY))",
        "# makefile (from 'Makefile', line 1)", "SHELL = /bin/sh",
        "# Files", "# makefile (from 'Makefile', line 70)", "test: X = target-specific",
    ])

    def test_values_origins_and_expansion(self):
        v = {x["name"]: x for x in M.parse_make_db(self.DB)}
        self.assertNotIn("CC", v)       # defaults and the environment are used for expansion, not listed
        self.assertNotIn("SHELL", v)
        self.assertNotIn("test", v)
        self.assertEqual(v["GCC"]["origin"], "command line")
        self.assertEqual(v["CF"]["value"], "-O2 -Wall -Isrc")
        self.assertEqual(v["ZS"]["value"], "clang -O2 -march=x86-64-v3  -shared cc .build")   # BREW_CF undefined: empty, as in make
        self.assertEqual(v["ZS"]["origin"], "Makefile:103")
        self.assertTrue(v["SIGNED_RUN"]["value"].startswith("$(if $(shell"))

    def test_expansion_terminates_on_a_cycle(self):
        self.assertIsInstance(M.expand("$(A)", {"A": "$(B)", "B": "$(A)"}), str)

    def test_make_command(self):
        self.assertEqual(M.make_command("make", "test", "/x/trace-shell", True, ["GCC=clang"]),
                         ["make", "test", "SHELL=/x/trace-shell", ".SHELLFLAGS=--mon-target=$@ -c", "GCC=clang"])
        self.assertEqual(M.make_command("make", "test", "/x/trace-shell", False), ["make", "test", "SHELL=/x/trace-shell"])
        self.assertEqual(M.make_command("make", "test", None, True), ["make", "test"])


def feed(mon, *lines):
    out = []
    for l in lines:
        out += mon.feed(l)
    return out


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        self.t += 0.25
        return self.t


def B(pid, level, target, cmd, cwd=None):
    return "@@MON@@\tB\t%s\t%d\t%s\t%s\t%s" % (pid, level, target, cwd or str(ROOT).replace("\\", "/"), cmd)


def E(pid, rc):
    return "@@MON@@\tE\t%s\t%d" % (pid, rc)


class Stream(unittest.TestCase):
    def mon(self, **kw):
        evs = []
        m = M.Monitor("all", compiler="gcc", clock=Clock(), wall=lambda: 1.7e9, family_of=GCC_, sink=evs.append, **kw)
        return m, evs

    def test_a_run_with_nesting_shell_calls_tests_and_a_failure(self):
        m, evs = self.mon()
        m.start({"vars": [{"name": "GCC", "value": "gcc"}]})
        feed(m,
             B(10, 0, "", "uname -s"), "MINGW64_NT", E(10, 0),                       # $(shell) while make reads the Makefile
             B(11, 0, "test", "gcc -O2 -march=x86-64-v3 -Isrc -c src/snapping.c -o .build/s.o"), E(11, 0),
             B(12, 0, "oracle", "/usr/bin/make -C experiments/00_probe all"),
             B(13, 1, "", "uname -s"), E(13, 0),
             B(14, 1, "f2", "python -m unittest discover -s tests -p 'test_x.py' -v"),
             "test_a (m.C.test_a) ... ok", "test_b (m.C.test_b)", "Docstring of b ... FAIL", "test_c (m.C.test_c) ... ",
             "noise printed by the test", "ERROR", "test_d (m.C.test_d) ... skipped 'no gcc'", "Ran 4 tests in 0.010s",
             "FAILED (failures=1, errors=1, skipped=1)", E(14, 1),
             E(12, 2),
             "make: *** [Makefile:1: oracle] Error 2")
        done = m.finish(2)[-1]
        begins = [e for e in evs if e["type"] == "begin"]
        self.assertEqual([(b["id"], b["kind"], b["target"], b["parent"], b["depth"], b["level"]) for b in begins], [
            (1, "shell-fn", None, None, 0, 0), (2, "recipe", "test", None, 0, 0), (3, "recipe", "oracle", None, 0, 0),
            (4, "shell-fn", None, 3, 1, 1), (5, "recipe", "f2", 3, 1, 1)])
        self.assertEqual(begins[1]["a"]["kind"], "compile")
        self.assertEqual(begins[1]["cwd"], ".")
        ends = {e["id"]: e for e in evs if e["type"] == "end"}
        self.assertEqual(ends[5]["tests"], {"ok": 1, "fail": 1, "error": 1, "skip": 1})
        self.assertEqual([t[0] for t in ends[5]["test_list"]], ["test_a (m.C.test_a)", "test_b (m.C.test_b)",
                                                               "test_c (m.C.test_c)", "test_d (m.C.test_d)"])
        self.assertEqual((ends[5]["ran"], ends[5]["summary"]), (4, "FAILED (failures=1, errors=1, skipped=1)"))
        self.assertEqual((ends[5]["status"], ends[3]["status"], ends[3]["rc"]), ("fail", "fail", 2))
        lines = [e for e in evs if e["type"] == "line"]
        self.assertEqual(lines[0], {"type": "line", "step": 1, "text": "MINGW64_NT"})
        self.assertIsNone(lines[-1]["step"])                    # make's own message, after every step closed
        self.assertEqual(done["type"], "done")
        s = done["summary"]
        self.assertEqual((s["steps"], s["recipes"], s["shell_fns"], s["compiles"], s["ran"]), (5, 3, 2, 1, 4))
        self.assertEqual(s["failed"], [3, 5])
        self.assertEqual(s["tests"]["fail"], 1)
        self.assertGreaterEqual(s["concepts"]["FP contraction"], 1)
        self.assertEqual([e["type"] for e in evs][0], "run")

    def test_make_level_comes_from_the_nesting_not_the_environment(self):
        """Under an outer make, Linux GNU make reports $(shell) calls and recipe lines with MAKELEVEL values that
        shift by different amounts (seen in CI: an inner recipe came out 2 levels down). Levels must not depend on it."""
        m, evs = self.mon()
        m.start()
        feed(m, B(1, 1, "", "uname -s"), E(1, 0), B(2, 2, "a", "echo x"), E(2, 0),
             B(3, 2, "b", "make -C sub inner"), B(4, 2, "", "uname -s"), E(4, 0), B(5, 4, "inner", "echo y"),
             B(6, 9, "inner", "make -C deeper x"), B(7, 3, "x", "true"), E(7, 0), E(6, 0), E(5, 0), E(3, 0))
        self.assertEqual([(e["id"], e["level"]) for e in evs if e["type"] == "begin"],
                         [(1, 0), (2, 0), (3, 0), (4, 1), (5, 1), (6, 1), (7, 2)])

    def test_durations_come_from_the_clock(self):
        m, evs = self.mon()
        m.start()
        feed(m, B(1, 0, "a", "true"), E(1, 0))
        end = next(e for e in evs if e["type"] == "end")
        self.assertAlmostEqual(end["dur"], 0.25)

    def test_unclosed_steps_are_closed_as_lost(self):
        m, evs = self.mon()
        m.start()
        feed(m, B(1, 0, "a", "make b"), B(2, 1, "b", "sleep 9"))
        feed(m, E(1, 143))                                      # the outer one ends; the inner one never said
        ends = [e for e in evs if e["type"] == "end"]
        self.assertEqual([(e["id"], e["status"]) for e in ends], [(2, "lost"), (1, "fail")])
        feed(m, B(3, 0, "c", "sleep 9"))
        m.finish(None)
        self.assertEqual(evs[-2]["status"], "lost")
        self.assertEqual(m.finish(None), [])                    # finishing twice is harmless

    def test_pid_reuse_closes_the_innermost_match(self):
        m, evs = self.mon()
        m.start()
        feed(m, B(7, 0, "a", "x"), E(7, 0), B(7, 0, "b", "y"), E(7, 1), E(99, 0))   # E for an unknown pid is ignored
        self.assertEqual([(e["id"], e["rc"]) for e in evs if e["type"] == "end"], [(1, 0), (2, 1)])

    def test_untagged_make_reports_every_line_as_a_recipe(self):
        m, evs = self.mon(tagged=False)
        m.start()
        feed(m, B(1, 0, "", "uname -s"), E(1, 0))
        self.assertEqual(evs[1]["kind"], "recipe")

    def test_a_failing_listener_does_not_stop_the_run(self):
        m = M.Monitor("t", sink=lambda ev: 1 / 0, clock=Clock(), family_of=GCC_)
        m.start()
        self.assertEqual(len(feed(m, B(1, 0, "t", "true"), "out", E(1, 0))), 3)
        self.assertTrue(m.errors)

    def test_c_test_totals(self):
        m, evs = self.mon()
        m.start()
        feed(m, B(1, 0, "test", ".build/test_snapping.exe"), "347 checks, 0 failures", E(1, 0))
        self.assertEqual(evs[-1]["checks"], {"checks": 347, "failures": 0})

    def test_output_kept_per_step_is_bounded(self):
        m, evs = self.mon()
        m.start()
        feed(m, B(1, 0, "t", "yes"), *["l%d" % i for i in range(M.OUT_KEEP + 50)], E(1, 0))
        self.assertEqual((evs[-1]["nlines"], evs[-1]["tail"][-1]), (M.OUT_KEEP + 50, "l%d" % (M.OUT_KEEP + 49)))
        self.assertEqual(len(m.state[1]["out"]), M.OUT_KEEP)

    def test_built_libraries_are_the_snapping_ones_that_exist(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "libsnap_on.so").write_bytes(b"x")
            (Path(d) / "liblap.so").write_bytes(b"x")
            m, evs = self.mon()
            m.start()
            cwd = d.replace("\\", "/")
            feed(m, B(1, 0, "lib", "gcc -shared src/snapping.c -o libsnap_on.so", cwd), E(1, 0),
                 B(2, 0, "lap", "gcc -shared src/laplace.c -o liblap.so", cwd), E(2, 0),
                 B(3, 0, "gone", "gcc -shared src/snapping.c -o gone.so", cwd), E(3, 0))
            self.assertEqual([(Path(p).name, sid) for p, sid in m.built_libraries()], [("libsnap_on.so", 1)])


class Recording(unittest.TestCase):
    def test_round_trip_listing_and_pruning(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(M, "KEEP_RUNS", 3):
            for i in range(5):
                r = M.Recorder("20260101-00000%d-test" % i, folder=d)
                r.write({"type": "run", "target": "test", "compiler": "gcc", "started": 1.0 + i})
                r.write({"type": "line", "step": None, "text": "ε ✔"})
                if i != 4:
                    r.write({"type": "done", "rc": i, "t": 2.5, "summary": {"steps": 7}})
                r.close()
            runs = M.list_runs(d)
            self.assertEqual([x["id"][-6:] for x in runs], ["4-test", "3-test", "2-test"])    # newest first, oldest pruned
            self.assertEqual((runs[0]["finished"], runs[1]["rc"], runs[1]["steps"]), (False, 3, 7))
            self.assertEqual(M.load_run(runs[1]["id"], d)[1]["text"], "ε ✔")
            with open(Path(d) / (runs[0]["id"] + ".jsonl"), "a", encoding="utf-8") as f:
                f.write('{"type": "li')                          # a run cut off mid-write
            self.assertEqual(len(M.load_run(runs[0]["id"], d)), 2)

    def test_run_ids_cannot_escape_the_folder(self):
        for bad in ("../x", "..", "a/b", "a\\b", "", ".hidden", None):
            with self.assertRaises(ValueError, msg=bad):
                M.run_path(bad)
        with self.assertRaises(FileNotFoundError):
            M.run_path("no-such-run")

    def test_find_step(self):
        evs = [{"type": "begin", "id": 1}, {"type": "begin", "id": 2}]
        self.assertEqual(M.find_step(evs, 2)["id"], 2)
        with self.assertRaises(KeyError):
            M.find_step(evs, 3)


class Hub(unittest.TestCase):
    def test_late_viewers_get_the_run_so_far_and_new_runs_restart(self):
        hub = M.LiveHub()
        hub.publish({"type": "run", "run": "a"})
        hub.publish({"type": "line", "text": "1"})
        got, gen = [], hub.follow(keepalive=0.05)

        def reader():
            for ev in gen:
                got.append(ev)
                if ev and ev.get("text") == "end":
                    return
        t = threading.Thread(target=reader, daemon=True)
        t.start()
        time.sleep(0.15)
        hub.publish({"type": "line", "text": "2"})
        hub.publish({"type": "run", "run": "b"})
        hub.publish({"type": "line", "text": "end"})
        t.join(3)
        evs = [e for e in got if e]
        self.assertEqual([e.get("run") or e.get("text") for e in evs], ["a", "1", "2", "b", "end"])
        self.assertIn(None, got)                                  # keepalives while idle


class Values(unittest.TestCase):
    def test_fma_is_exact_and_independent_of_math_fma(self):
        r = random.Random(5)
        for _ in range(3000):
            a, b, c = (r.uniform(-1e3, 1e3) for _ in range(3))
            self.assertEqual(M._fma(a, b, c), float(F(a) * F(b) + F(c)))
        with mock.patch.object(math, "fma", lambda *a: 0.0, create=True):
            self.assertEqual(M._fma(2.0, 3.0, 1.0), 7.0)

    def test_correctly_rounded_log(self):
        self.assertEqual(M.ln_cr(0.5), -0.6931471805599453)
        self.assertEqual(M.ln_cr(0.25), -1.3862943611198906)

    def test_snap_helpers(self):
        self.assertEqual([M.snap_lambda_for(x) for x in (10.0, 8.0, 1.0, 0.3)], [16.0, 8.0, 1.0, 0.5])
        self.assertEqual(M.snap_round(8.0, 16.0), 16.0)           # tie goes to +inf
        self.assertEqual(M.snap_round(-8.0, 16.0), 0.0)
        self.assertEqual(M.snap_round(7.999, 16.0), 0.0)
        self.assertEqual((M.clamp(5, 3), M.clamp(-5, 3), M.clamp(1, 3)), (3, -3, 1))

    def test_the_thesis_property_fused_is_never_worse(self):
        r = random.Random(9)
        for _ in range(400):
            w = M.walk(1.0, 1000.0, 10.0, r.choice((1, -1)), r.uniform(1e-9, 1.0))
            c = w["contraction"]
            self.assertTrue(c["fused_not_worse"], w["inputs"])
            self.assertLessEqual(abs(c["err_fused_ulps"]), 0.5)
            self.assertFalse(c["out_differs"])

    def test_a_power_of_two_lambda_cannot_be_changed_by_contraction(self):
        for u in (0.1, 0.4, 0.77):
            self.assertFalse(M.walk(0.3, 100.0, 1.0, 1, u)["contraction"]["pre_differs"])
        self.assertEqual(M.find_witnesses(0.3, 100.0, 1.0, 1, n=1, limit=300), ([], 300))

    def test_witnesses_really_differ(self):
        us, tries = M.find_witnesses(1.0, 1000.0, 10.0, 1, n=3, seed=2)
        self.assertEqual(len(us), 3)
        for u in us:
            self.assertTrue(M.walk(1.0, 1000.0, 10.0, 1, u)["contraction"]["pre_differs"])

    def test_walk_rows_and_validation(self):
        w = M.walk(5000.0, 1000.0, 10.0, -1, 0.4)
        rows = {r["n"]: r for r in w["rows"]}
        self.assertEqual(rows["#6"]["value"]["repr"], "1000.0")   # clamped
        self.assertEqual(rows["#3"]["value"]["repr"], "-10.0")
        self.assertEqual(rows["Λ"]["value"]["repr"], "16.0")
        out = float(rows["#8"]["unfused"]["repr"])
        self.assertTrue(out == 1000.0 or out % 16.0 == 0.0, out)    # on the Λ grid, or clamped to B
        self.assertEqual(M.walk(1.0, 5.0, 10.0, 1, 0.4)["param_flags"], ["lambda >= B (Theorem 1 needs lambda < B)"])
        for args in ((1.0, 1000.0, 10.0, 1, 0.0), (1.0, 1000.0, 10.0, 1, 1.0), (1.0, 1000.0, 10.0, 2, 0.4),
                     (math.nan, 1000.0, 10.0, 1, 0.4), (1.0, -1.0, 10.0, 1, 0.4), (1.0, 1000.0, 0.0, 1, 0.4)):
            self.assertIn("error", M.walk(*args), args)


ASM_PE = """snap_pre:                               # @snap_pre
.seh_proc snap_pre
	subq	$72, %rsp
	.seh_stackalloc 72
	vmulsd	%xmm1, %xmm2, %xmm7
	callq	ln_cr
	vfmadd213sd	%xmm6, %xmm7, %xmm0     # xmm0 = (xmm7 * xmm0) + xmm6
	retq
	.seh_endproc
other:
	ret
"""
ASM_ELF = """	.globl	snap_pre
	.type	snap_pre, @function
snap_pre:
.LFB1:
	.cfi_startproc
	mulsd	%xmm2, %xmm1
	addsd	%xmm1, %xmm0
.L3:
	ret
	.cfi_endproc
.LFE1:
	.size	snap_pre, .-snap_pre
next_fn:
	ret
"""
ASM_MACHO = """_snap_pre:
	fmul	d1, d2, d3
	fmadd	d0, d1, d4, d0
	ret
_other:
	ret
"""
IR = """define dso_local double @snap_round(double %0) {
  ret double %0
}
define dso_local double @snap_pre(double %0, double %1) #5 {
  %12 = fmul double %2, %11
  %14 = tail call double @llvm.fmuladd.f64(double %12, double %13, double %10)
  %15 = fadd reassoc nsz double %14, %1
  ret double %15
}
"""
GIMPLE = """;; Function snap_round (snap_round, funcdef_no=1)

x
;; Function snap_pre (snap_pre, funcdef_no=49)

Removing basic block 5
double snap_pre (double f)
{
  sl_10 = _1 * lambda_9(D);
  _13 = .FMA (_2, sl_10, _16); [tail call]
  return _13;
}

;; Function snap_mechanism (snap_mechanism)
"""


class Codegen(unittest.TestCase):
    def test_extract_and_classify_assembly(self):
        pe = M.extract_asm(ASM_PE, "snap_pre")
        self.assertNotIn(".seh_", pe)
        self.assertNotIn("other", pe)
        self.assertEqual(M.asm_ops(pe)["fused"], ["vfmadd213sd"])
        elf = M.asm_ops(M.extract_asm(ASM_ELF, "snap_pre"))
        self.assertEqual((elf["fused"], elf["mul"], elf["add"]), ([], ["mulsd"], ["addsd"]))
        self.assertNotIn("next_fn", M.extract_asm(ASM_ELF, "snap_pre"))
        mach = M.asm_ops(M.extract_asm(ASM_MACHO, "snap_pre"))
        self.assertEqual((mach["fused"], mach["mul"]), (["fmadd"], ["fmul"]))
        self.assertEqual(M.extract_asm(ASM_PE, "missing"), "")
        self.assertTrue(M.asm_ops("\tfldl\t40(%rsp)\n\tfmull\t40(%rsp)\n\tfaddl\t48(%rsp)\n\tfstpl\t40(%rsp)\n")["x87"])

    def test_extract_and_classify_ir(self):
        ir = M.extract_ir(IR, "snap_pre")
        self.assertTrue(ir.startswith("define dso_local double @snap_pre"))
        self.assertNotIn("snap_round", ir)
        self.assertEqual(M.ir_ops(ir), {"fmuladd": 1, "fma": 0, "fmul": 1, "fadd": 1, "flags": ["nsz", "reassoc"]})
        g = M.extract_gimple(GIMPLE, "snap_pre")
        self.assertNotIn("Removing", g)
        self.assertNotIn("snap_mechanism", g)
        self.assertEqual(M.gimple_ops(g), {"fma": 1, "mul": 1, "add": 0})

    def test_verdicts(self):
        self.assertIn("one rounding instead of two", M.codegen_verdict("clang", ASM_PE, IR)["text"])
        self.assertIn("reassociation flags", M.codegen_verdict("clang", ASM_PE, IR)["text"])
        split = M.codegen_verdict("clang", ASM_ELF, IR.replace("reassoc nsz ", ""))
        self.assertFalse(split["fused"])
        self.assertIn("no FMA instruction", split["text"])
        self.assertIn("widening_mul", M.codegen_verdict("gcc", ASM_PE, GIMPLE)["text"])
        self.assertIn("No contraction", M.codegen_verdict("gcc", ASM_ELF, "")["text"])

    def test_args_drop_outputs_and_link_inputs(self):
        cc, flags, srcs = M.codegen_args(["gcc", "-O2", "-march=x86-64-v3", "-D", "LN_MODE=1", "-Isrc", "-fPIC", "-shared", "-c",
                                          "src/snapping.c", "tests/t.c", "x.o", "-o", ".build/x.so", "-L/opt", "-lmpfr", "-l", "m",
                                          "-Wl,-rpath,/x", "-fpass-plugin=.build/dpbound.so", "-MF", "d.d"])
        self.assertEqual((cc, srcs), ("gcc", ["src/snapping.c", "tests/t.c"]))
        self.assertEqual(flags, ["-O2", "-march=x86-64-v3", "-D", "LN_MODE=1", "-Isrc", "-fPIC"])

    def test_steps_without_a_c_compile_are_refused(self):
        self.assertIn("error", M.codegen("python tools/x.py"))
        self.assertIn("error", M.codegen("gcc -shared a.o -o x.so"))
        self.assertIn("error", M.codegen("gcc -c src/snapping.c", str(ROOT), fn="x; rm"))


class NmParse(unittest.TestCase):
    def nm(self, out, system="Linux", functions=("snap_pre", "ln_cr", "gone")):
        with mock.patch.object(M.shutil, "which", lambda n: "/usr/bin/nm"), \
                mock.patch.object(M.subprocess, "run", lambda *a, **k: mock.Mock(returncode=0, stdout=out, stderr="")), \
                mock.patch.object(M.platform, "system", lambda: system):
            return M.nm_symbols("x", functions)

    def test_elf(self):
        r = self.nm("0000000000001139 T snap_pre\n0000000000001200 T ln_cr\n                 U mpfr_log\n"
                    "                 U log@GLIBC_2.29\n                 U floor\n                 w __gmon_start__\n")
        self.assertEqual((r["defined"], r["missing"]), (["ln_cr", "snap_pre"], ["gone"]))
        self.assertEqual(r["imports"]["MPFR (-lmpfr)"], ["mpfr_log"])
        self.assertIn("floor", r["imports"]["libm / C runtime math"])

    def test_pe_import_thunks(self):
        r = self.nm("00000003be631870 T ln_cr\n00000003be632138 T mpfr_log\n00000003be6394d0 I libmpfr_6_dll_iname\n"
                    "00000003be63a000 I __imp_mpfr_log\n00000003be63a008 I __imp_floor\n")
        self.assertEqual(r["dlls"], ["libmpfr-6.dll"])
        self.assertEqual(r["imports"], {"MPFR (-lmpfr)": ["mpfr_log"], "libm / C runtime math": ["floor"]})
        self.assertEqual(r["defined"], ["ln_cr"])

    def test_macho_underscores(self):
        r = self.nm("0000000000003f00 T _snap_pre\n                 U _mpfr_log\n", system="Darwin")
        self.assertEqual((r["defined"], r["imports"]), (["snap_pre"], {"MPFR (-lmpfr)": ["mpfr_log"]}))

    def test_no_nm(self):
        with mock.patch.object(M.shutil, "which", lambda n: None):
            self.assertIn("error", M.nm_symbols("x"))

    def test_step_symbols_refuse_outside_the_repo_and_missing_files(self):
        mk = lambda out: {"cwd": ".", "a": {"parts": [{"kind": "compile", "output": out, "symbols": []}]}}
        self.assertIn("outside", M.step_symbols(mk("../../etc/passwd"))["error"])
        self.assertIn("no longer exists", M.step_symbols(mk(".build/never-built.so"))["error"])
        self.assertIn("error", M.step_symbols({"cwd": ".", "a": {"parts": [{"kind": "print"}]}}))


class Printer(unittest.TestCase):
    def test_ascii_console_gets_ascii(self):
        class Out:
            encoding = "cp1252"
            buf = ""

            def write(self, s):
                s.encode("cp1252")            # would raise on ⊗
                self.buf += s

            def flush(self):
                pass
        o = Out()
        p = M.Printer(out=o)
        p({"type": "run", "target": "t", "compiler": "c", "run": "r", "trace": True})
        b = {"type": "begin", "id": 1, "kind": "recipe", "depth": 0, "target": "t",
             "a": M.analyze("gcc -O2 -ffp-contract=off -c src/snapping.c", str(ROOT), family_of=GCC_)}
        p(b)
        p({"type": "end", "id": 1, "status": "ok", "rc": 0, "dur": 0.1, "ran": None, "tests": {}, "checks": None})
        p({"type": "done", "rc": 0, "t": 1.0, "summary": {"recipes": 1, "shell_fns": 0, "compiles": 1, "tests": {}, "ran": 0, "failed": []}})
        self.assertIn("(x)", o.buf)
        self.assertIn("< [1] ok", o.buf)


def _compiler(name):
    path = shutil.which(name)
    if not path:
        return None
    fam = M.compiler_family(path)
    return path if fam in ("gcc", "clang") else None


X86 = platform.machine().lower() in ("x86_64", "amd64")
ARM = platform.machine().lower() in ("arm64", "aarch64")


@unittest.skipUnless(X86 and sys.platform != "darwin", "x86-64 GCC/clang only (the table is x86's; macOS gcc is clang)")
class LiveCodegen(unittest.TestCase):
    """Predicted (docs/11-ledger.md) against emitted, for every compiler on this machine."""
    CONFIGS = [("-O2", "-march=x86-64-v3"), ("-O2", "-march=x86-64-v3", "-ffp-contract=off"), ("-O2",),
               ("-O0", "-march=x86-64-v3"), ("-O1", "-march=x86-64-v3"), ("-O3", "-march=x86-64-v3")]

    def check(self, cc):
        for flags in self.CONFIGS:
            cmd = " ".join([cc.replace("\\", "/"), *flags, "-Isrc", "-fPIC", "-c", "src/snapping.c", "-o", "x.o"])
            r = M.codegen(cmd, str(ROOT))
            if any("mpfr.h" in e for e in r["errors"]):
                self.skipTest("MPFR headers not installed for " + cc)
            self.assertEqual(r["errors"], [], cmd)
            self.assertEqual(r["fn"], "snap_pre")
            predicted = M.analyze(cmd, str(ROOT))["parts"][0]["fp"]["fused"]
            self.assertIsNotNone(predicted, cmd)
            self.assertEqual(r["verdict"]["fused"], predicted, "%s: predicted %s, emitted %s" % (cmd, predicted, r["asm"]))
            self.assertTrue(any(l["text"].strip().startswith("return DP_BOUND_OPS") for l in r["src_lines"]))
            if r["family"] == "clang":
                self.assertEqual(M.ir_ops(r["ir"])["fmuladd"] > 0, "-ffp-contract=off" not in flags, cmd)

    def test_clang(self):
        cc = _compiler("clang")
        if not cc or M.compiler_family(cc) != "clang":
            self.skipTest("no clang")
        self.check(cc)

    def test_gcc(self):
        cc = _compiler("gcc")
        if not cc or M.compiler_family(cc) != "gcc":
            self.skipTest("no GCC (macOS gcc is clang)")
        self.check(cc)


def _make_and_shell():
    make = plat.make_program()
    ts = plat.trace_shell(ROOT, make)
    if not ts or not M.make_tags_targets(make):
        return None, None
    return make, ts


SUB = "inner:\n\t@echo in-inner\n"
TOP = """X := $(shell echo parsed)
all: a b
\t@echo all-done $(X)
a:
\t@echo in-a
\t@printf 'test_one (m.C.test_one) ... ok\\ntest_two (m.C.test_two) ... FAIL\\n'
b:
\t@$(MAKE) --no-print-directory -C sub inner
\t-@exit 3
"""


class LiveMake(unittest.TestCase):
    """A real make through the real tools/trace-shell, read by the Monitor exactly as the server and CLI read it."""

    def setUp(self):
        self.make, self.ts = _make_and_shell()
        if not self.make:
            self.skipTest("needs GNU make >= 3.82 and a POSIX sh (MSYS2 make on Windows)")

    def test_targets_nesting_shell_calls_status_and_tests(self):
        self.check_run(None)

    def test_the_same_under_an_outer_make(self):
        """`make reproduce` runs this suite, so the traced make inherits MAKELEVEL=1 (and MAKEFLAGS) from it."""
        self.check_run({**os.environ, "MAKELEVEL": "1", "MAKEFLAGS": ""})

    def check_run(self, env):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "sub").mkdir()
            (Path(d) / "Makefile").write_text(TOP, encoding="utf-8", newline="\n")
            (Path(d) / "sub" / "Makefile").write_text(SUB, encoding="utf-8", newline="\n")
            evs = []
            mon = M.Monitor("all", sink=evs.append, family_of=GCC_)
            mon.start()
            # one merged stream, as the server and the CLI read it: markers (stderr) stay in order with the output
            p = subprocess.run(M.make_command(self.make, "all", self.ts, True), cwd=d, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
            for line in p.stdout.splitlines():
                mon.feed(line)
            mon.finish(p.returncode)
        self.assertEqual(p.returncode, 0, p.stdout)
        begins = [e for e in evs if e["type"] == "begin"]
        recipes = [(b["target"], b["cmd"]) for b in begins if b["kind"] == "recipe"]
        self.assertEqual([t for t, _ in recipes], ["a", "a", "b", "inner", "b", "all"])
        self.assertTrue(any(b["kind"] == "shell-fn" and b["cmd"] == "echo parsed" for b in begins))
        inner = next(b for b in begins if b["target"] == "inner")
        sub = next(b for b in begins if b["target"] == "b" and "make" in b["cmd"].lower())
        self.assertEqual((inner["parent"], inner["level"], inner["cwd"].endswith("sub")), (sub["id"], 1, True))
        self.assertEqual(sub["a"]["kind"], "submake")
        ends = {e["id"]: e for e in evs if e["type"] == "end"}
        failing = next(b for b in begins if b["cmd"] == "exit 3")
        self.assertEqual((ends[failing["id"]]["rc"], ends[failing["id"]]["status"]), (3, "fail"))
        self.assertEqual(evs[-1]["summary"]["failed"], [failing["id"]])
        printer = next(b for b in begins if b["cmd"].startswith("printf"))
        self.assertEqual(ends[printer["id"]]["tests"], {"ok": 1, "fail": 1})

    def test_variables_of_the_real_makefile(self):
        v = {x["name"]: x for x in M.make_vars(self.make, ROOT, ["GCC=my-cc"])["vars"]}
        self.assertEqual((v["GCC"]["value"], v["GCC"]["origin"]), ("my-cc", "command line"))
        self.assertTrue(v["ZS"]["value"].startswith("my-cc " + v["ORACLE_CF"]["value"]))
        self.assertTrue(v["ORACLE_CF"]["origin"].startswith("Makefile:"))


class LiveProbe(unittest.TestCase):
    """The probe against the libraries `make libpair` built: the on build fuses, the off build does not."""

    def test_on_and_off(self):
        so = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
        on, off = ROOT / ".build" / ("libsnap_on" + so), ROOT / ".build" / ("libsnap_off" + so)
        if not (on.exists() and off.exists()):
            self.skipTest("build them with make libpair")
        if not (X86 or ARM):
            self.skipTest("unknown architecture")
        r = M.run_probe([str(on), str(off), str(ROOT / ".build" / ("missing" + so))])
        got = {Path(l["lib"]).name: l for l in r["libs"]}
        if "error" in got[on.name]:
            self.skipTest("could not load the library here: " + got[on.name]["error"])
        self.assertEqual(got[on.name]["verdict"], "fused")
        self.assertEqual(got[off.name]["verdict"], "unfused")
        self.assertIn("error", got["missing" + so])
        for d in got[on.name]["draws"]:
            self.assertNotEqual(d["fused"]["hex"], d["unfused"]["hex"])   # each draw discriminates
            self.assertEqual(d["out"]["hex"], d["out_expected"]["hex"])


class Server(unittest.TestCase):
    """The /monitor endpoints of the graph server, on a free port, with a temporary runs folder."""

    @classmethod
    def setUpClass(cls):
        import graph
        from http.server import ThreadingHTTPServer
        cls.graph = graph
        cls.tmp = tempfile.TemporaryDirectory()
        cls.patch = mock.patch.object(M, "RUNS", Path(cls.tmp.name))
        cls.patch.start()
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), graph.H)
        cls.base = "http://127.0.0.1:%d" % cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cc = shutil.which("clang") or shutil.which("gcc") or "gcc"
        rec = M.Recorder("20260101-000000-lib")
        for ev in ({"type": "run", "run": "20260101-000000-lib", "target": "lib", "cc_id": None, "started": 1.0},
                   {"type": "begin", "id": 1, "cwd": ".", "kind": "recipe",
                    "cmd": "%s -O2 %s-Isrc -fPIC -shared src/snapping.c -o .build/never-built.so -lmpfr" % (cc.replace("\\", "/"), "-march=x86-64-v3 " if X86 else ""),
                    "a": M.analyze("gcc -O2 -fPIC -shared src/snapping.c -o .build/never-built.so", str(ROOT), family_of=GCC_)},
                   {"type": "done", "rc": 0, "t": 1.0, "summary": {"steps": 1}}):
            rec.write(ev)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.patch.stop()
        cls.tmp.cleanup()

    def get(self, path, token=False, host=None):
        """token=True sends the per-launch token the served pages carry; host overrides the Host header."""
        if token:
            path += ("&" if "?" in path else "?") + "t=" + self.graph.TOKEN
        req = urllib.request.Request(self.base + path, headers={"Host": host} if host else {})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.status, r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            with e:
                return e.code, e.read().decode("utf-8")

    def test_only_this_machine_and_its_own_pages_can_use_the_server(self):
        """Any page open in the browser can send a GET to localhost, and a DNS-rebinding page can read the
        reply. So every request must name this machine in Host, and the endpoints that run processes
        (make, the compiler, the built libraries) also need the per-launch token only the served pages have."""
        for path in ("/", "/graph.json", "/monitor", "/monitor/runs", "/monitor/values?U=0.4"):
            self.assertEqual(self.get(path, host="evil.example:8777")[0], 403, path)
            self.assertEqual(self.get(path)[0], 200, path)
        self.assertEqual(self.get("/monitor/values?U=0.4", host="localhost:8777")[0], 200)
        self.assertEqual(self.get("/monitor/values?U=0.4", host="[::1]:8777")[0], 200)
        for path in ("/run/lib", "/monitor/codegen?run=20260101-000000-lib&step=1", "/monitor/probe"):
            self.assertEqual(self.get(path)[0], 403, path)
            self.assertEqual(self.get(path + ("&" if "?" in path else "?") + "t=wrong")[0], 403, path)
        for page in ("/", "/monitor"):                  # the pages that make those requests carry the token
            body = self.get(page)[1]
            self.assertIn(self.graph.TOKEN, body, page)
            self.assertNotIn("__AI_TOKEN__", body, page)

    def test_page(self):
        code, body = self.get("/monitor")
        self.assertEqual(code, 200)
        self.assertIn("<title>Execution monitor</title>", body)
        self.assertEqual(self.get("/monitor/")[0], 200)
        self.assertEqual(self.get("/monitor/nope")[0], 404)

    def test_runs_and_run(self):
        code, body = self.get("/monitor/runs")
        self.assertEqual([r["id"] for r in json.loads(body)], ["20260101-000000-lib"])
        code, body = self.get("/monitor/run?id=20260101-000000-lib")
        self.assertEqual([e["type"] for e in json.loads(body)], ["run", "begin", "done"])
        for bad in ("../../etc/passwd", "nope", ""):
            self.assertEqual(self.get("/monitor/run?id=" + bad)[0], 404, bad)

    def test_values(self):
        code, body = self.get("/monitor/values?f=1&B=1000&lam=10&S=1&U=0.4")
        self.assertEqual(code, 200)
        self.assertTrue(json.loads(body)["contraction"]["fused_not_worse"])
        found = json.loads(self.get("/monitor/values?f=1&B=1000&lam=10&S=-1&find=1&seed=4")[1])
        self.assertTrue(found["contraction"]["pre_differs"])
        self.assertEqual(found["found"]["seed"], 4)
        self.assertIn("exact", json.loads(self.get("/monitor/values?f=1&B=100&lam=1&S=1&find=1")[1])["error"])
        self.assertEqual(self.get("/monitor/values?f=x")[0], 400)
        self.assertIn("error", json.loads(self.get("/monitor/values?U=2")[1]))

    def test_probe_refuses_bad_parameters_and_waits_for_a_run(self):
        self.assertEqual(self.get("/monitor/probe?lam=-1", token=True)[0], 400)
        busy = threading.Lock()
        busy.acquire()                                  # as if a make run held .build/
        with mock.patch.object(self.graph, "RUN_LOCK", busy):
            code, body = self.get("/monitor/probe", token=True)
        self.assertEqual(code, 409)
        self.assertIn("in progress", json.loads(body)["error"])

    def test_symbols_and_codegen(self):
        code, body = self.get("/monitor/symbols?run=20260101-000000-lib&step=1")
        self.assertIn("no longer exists", json.loads(body)["error"])
        self.assertEqual(self.get("/monitor/codegen?run=20260101-000000-lib&step=9", token=True)[0], 404)
        self.assertEqual(self.get("/monitor/codegen?run=../x&step=1", token=True)[0], 404)
        if not (shutil.which("clang") or shutil.which("gcc")):
            self.skipTest("no C compiler")
        r = json.loads(self.get("/monitor/codegen?run=20260101-000000-lib&step=1&fn=snap_pre", token=True)[1])
        if any("mpfr.h" in e for e in r.get("errors", [])):
            self.skipTest("MPFR headers not installed")
        self.assertEqual((r["fn"], r["errors"]), ("snap_pre", []))
        if X86 or ARM:                                  # both have an FMA instruction under these flags
            self.assertTrue(r["verdict"]["fused"])

    def test_live_stream_replays_the_current_run(self):
        hub = self.graph.HUB
        hub.publish({"type": "run", "run": "live-test"})
        hub.publish({"type": "line", "step": None, "text": "hello"})
        with urllib.request.urlopen(self.base + "/monitor/live", timeout=10) as r:
            self.assertEqual(r.headers["Content-Type"], "text/event-stream")
            got = []
            while len(got) < 2:
                line = r.readline().decode("utf-8").strip()
                if line.startswith("data: "):
                    got.append(json.loads(line[6:]))
        self.assertEqual([g.get("run") or g.get("text") for g in got], ["live-test", "hello"])


if __name__ == "__main__":
    unittest.main()
