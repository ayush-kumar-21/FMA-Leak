#!/usr/bin/env python3
"""Execution monitor: what `make <target>` actually runs, step by step, with the compiler-design reading of each step.

    python tools/monitor.py run reproduce [GCC=clang ...]   run a target under the monitor, record it in .monitor/runs/
    python tools/monitor.py show [RUN] [--step N] [--output] print a recorded run (default: the latest)
    python tools/monitor.py list                            recorded runs
    python tools/monitor.py values [--f F --B B --lam L --S S --U U | --find]   walk snap_mechanism's spec steps exactly
    python tools/monitor.py codegen RUN STEP [--fn NAME]    source -> IR -> assembly for one compile step
    python tools/monitor.py symbols RUN STEP                the linked symbol table of the file a step produced

How it sees inside make: every recipe line, and every $(shell ...), runs through tools/trace-shell, and
.SHELLFLAGS='--mon-target=$@ -c' hands the wrapper the target. The wrapper prints a begin marker before the line and
an end marker with its exit status after. Monitor turns those, and the output between them, into events (run, begin,
line, end, vars, probe, done) that the CLI prints, the graph server streams to /monitor, and both record as JSON lines.
Commands a script runs internally (tools/matrix.sh) are not recipe lines, so they are not seen one by one.

Every "predicted" verdict here comes from this project's own measurements (docs/11-ledger.md, docs/30-criterion-
validation.md); the codegen view compiles the step again and shows what the compiler really emitted.
"""
import argparse
import ast
import json
import math
import os
import platform
import random
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from decimal import Decimal, localcontext
from fractions import Fraction as F
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUNS = ROOT / ".monitor" / "runs"
KEEP_RUNS = 40
MARK = "@@MON@@\t"
SHELLFLAGS = ".SHELLFLAGS=--mon-target=$@ -c"
OUT_KEEP = 400          # output lines kept per step for the end event's tail and the CLI


# ---- markers and paths ------------------------------------------------------------------------------------------

def _int(s, default=None):
    try:
        return int(s)
    except (TypeError, ValueError):
        return default


def parse_marker(line):
    """One trace-shell marker line -> {"m": "B"|"E", ...}, or None for an ordinary output line."""
    if not line.startswith(MARK):
        return None
    f = line.rstrip("\r\n").split("\t")
    if len(f) >= 7 and f[1] == "B":
        return {"m": "B", "pid": f[2], "level": _int(f[3], 0), "target": f[4], "cwd": f[5], "cmd": "\t".join(f[6:])}
    if len(f) >= 4 and f[1] == "E":
        return {"m": "E", "pid": f[2], "rc": _int(f[3])}
    return None


def _root_forms(root=ROOT):
    """The spellings a working directory under root can arrive in: native, forward-slashed, MSYS (/d/...)."""
    s = str(root).replace("\\", "/").rstrip("/")
    forms = {s}
    m = re.match(r"^([A-Za-z]):/(.*)$", s)
    if m:
        forms.add("/%s/%s" % (m.group(1).lower(), m.group(2)))
    return forms


def rel(path, root=ROOT):
    """A path as the user thinks of it: relative to the repo when it is inside it."""
    p = str(path).replace("\\", "/").rstrip("/")
    for r in _root_forms(root):
        if p.lower() == r.lower():
            return "."
        if p.lower().startswith(r.lower() + "/"):
            return p[len(r) + 1:]
    return p


def native_path(p):
    """An MSYS path (/d/x) as Windows understands it (D:/x); unchanged elsewhere."""
    p = str(p)
    if os.name == "nt":
        m = re.match(r"^/([A-Za-z])(/.*)?$", p)
        if m:
            return "%s:%s" % (m.group(1).upper(), m.group(2) or "/")
    return p


# ---- what a command is ----------------------------------------------------------------------------------------

STAGES = [
    ("preprocess", "Preprocess"), ("parse", "Parse"), ("semantic", "Semantic analysis"), ("ir", "IR generation"),
    ("optimize", "Optimise"), ("codegen", "Code generation"), ("assemble", "Assemble"), ("link", "Link"),
]
STAGE_IDS = [s for s, _ in STAGES]

# Project macros and what each value selects (src/snapping.c, src/laplace.c).
MACROS = {
    "LN_MODE": {"0": "LN is correctly rounded: MPFR with Ziv's can_round loop, one rounding (the spec's assumption #2)",
                "1": "smartnoise-core's double rounding: MPFR log at 118 bits, rounded again to 53 bits",
                "2": "diffprivlib's fallback: plain libm log(), not correctly rounded"},
    "LAP_MODE": {"0": "diffprivlib Laplace with the platform libm log and cos",
                 "1": "diffprivlib Laplace with correctly rounded (MPFR) log and cos"},
    "SNAP_INJECT_LOG_ULPS": {"*": "test hook: the fast path's log is pushed this many ulps (worst-case libm error at the envelope's edge)"},
    "SNAP_INJECT_Y_ULPS": {"*": "test hook: the fast path's pre-snap value is pushed this many ulps (any fusing/reassociation inside the envelope)"},
}

FMA_ARCHES = {"x86-64-v3", "x86-64-v4", "haswell", "broadwell", "skylake", "skylake-avx512", "cascadelake",
              "cooperlake", "icelake-client", "icelake-server", "tigerlake", "rocketlake", "alderlake", "raptorlake",
              "meteorlake", "sapphirerapids", "graniterapids", "emeraldrapids", "arrowlake", "lunarlake",
              "znver1", "znver2", "znver3", "znver4", "znver5", "bdver2", "bdver3", "bdver4"}
NO_FMA_ARCHES = {"x86-64", "x86-64-v2", "core2", "nehalem", "westmere", "sandybridge", "ivybridge", "pentium4",
                 "i686", "i386", "k8", "btver1", "btver2", "bdver1"}

_FAMILY = {}


def compiler_family(cc):
    """'gcc' | 'clang' | 'unknown', from the compiler's own --version (macOS 'gcc' is clang)."""
    if cc in _FAMILY:
        return _FAMILY[cc]
    fam = "unknown"
    try:
        r = subprocess.run([native_path(cc), "--version"], capture_output=True, text=True, errors="replace", timeout=15)
        out = (r.stdout + r.stderr).lower()
        fam = "clang" if "clang" in out else "gcc" if ("gcc" in out or "free software foundation" in out) else "unknown"
    except (OSError, subprocess.TimeoutExpired):
        name = Path(cc).name.lower()
        fam = "clang" if "clang" in name else "gcc" if "gcc" in name else "unknown"
    _FAMILY[cc] = fam
    return fam


def split_commands(cmd):
    """A recipe line -> its simple commands, split at && || ; | and newlines outside quotes and $( ) / ( )."""
    parts, buf, q, depth, i = [], [], None, 0, 0
    while i < len(cmd):
        c = cmd[i]
        if q:
            buf.append(c)
            if c == "\\" and q == '"' and i + 1 < len(cmd):
                buf.append(cmd[i + 1]); i += 2; continue
            if c == q:
                q = None
            i += 1; continue
        if c in "'\"":
            q = c; buf.append(c); i += 1; continue
        if c == "\\" and i + 1 < len(cmd):
            buf.append(cmd[i:i + 2]); i += 2; continue
        if c == "(" and (depth or cmd[i - 1:i] == "$"):    # $( ... ) is one word; a bare ( ... ) group is split inside
            depth += 1
        elif c == ")" and depth:
            depth -= 1
        if depth == 0:
            two = cmd[i:i + 2]
            if two in ("&&", "||"):
                parts.append("".join(buf)); buf = []; i += 2; continue
            if c in ";\n" or (c == "|" and two != "||"):
                parts.append("".join(buf)); buf = []; i += 1; continue
        buf.append(c); i += 1
    parts.append("".join(buf))
    out = []
    for p in parts:
        toks = p.strip()
        # control keywords and grouping carry no command of their own
        while True:
            m = re.match(r"^(?:if|then|else|elif|do|while|until|!|\{|\()\s+|^\(", toks)
            if not m:
                break
            toks = toks[m.end():].strip()
        while True:      # closers of a group opened in an earlier part: `}`, `fi`, `done`, an unbalanced `)`
            new = re.sub(r"(?:^|\s+)(?:\}|fi|done)$", "", toks).strip()
            if new.endswith(")") and new.count(")") > new.count("("):
                new = new[:-1].strip()
            if new == toks:
                break
            toks = new
        if toks and toks not in ("fi", "done", "}", ")", "else", "then"):
            out.append(toks)
    return out


def tokenize(part):
    """shlex tokens; falls back to whitespace when quoting is unbalanced (make has already expanded the line)."""
    try:
        return shlex.split(part, posix=True)
    except ValueError:
        return part.split()


def _strip_env_and_redirects(tokens):
    env, reads, writes, rest = {}, [], [], []
    i = 0
    while i < len(tokens) and re.match(r"^[A-Za-z_]\w*=", tokens[i]):
        k, v = tokens[i].split("=", 1); env[k] = v; i += 1
    while i < len(tokens):
        t = tokens[i]
        m = re.match(r"^(\d?>>?|&>|<)(?!=)(.*)$", t)    # not '>=3.13', a quoted argument shlex has unquoted
        if m:
            target = m.group(2)
            if not target and i + 1 < len(tokens):
                target = tokens[i + 1]; i += 1
            if target and not target.startswith("&") and target != "/dev/null":
                (reads if m.group(1) == "<" else writes).append(target)
            i += 1; continue
        rest.append(t); i += 1
    return env, reads, writes, rest


def _is_compiler(base):
    return bool(re.search(r"(?:^|[-/])(?:gcc|g\+\+|clang|clang\+\+|cc|c\+\+)(?:-\d+(?:\.\d+)*)?$", base))


def _first_paragraph(text, n=240):
    return " ".join(text.strip().split("\n\n")[0].split())[:n]


def describe_file(path):
    """One line saying what a script is, from its docstring or leading comment."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    if str(path).endswith(".py") or text.startswith("#!/usr/bin/env python"):
        try:
            doc = ast.get_docstring(ast.parse(text))
            if doc:
                return _first_paragraph(doc)
        except SyntaxError:
            pass
    for line in text.splitlines()[:15]:
        s = line.strip()
        if s.startswith("#") and not s.startswith("#!") and len(s) > 10:
            return s.strip("# ")[:240]
    return ""


def flag_info(flag, fam):
    """(stage, concept, meaning) for one compiler flag, or None for flags with no compiler-design reading."""
    f = flag
    m = re.match(r"^-O(\w*)$", f)
    if m:
        lvl = m.group(1) or "1"
        meaning = {
            "0": "no optimisation passes: every value round-trips through memory, nothing is folded or fused (except Clang's front-end contraction)",
            "1": "basic passes: constant propagation, dead-code elimination, common-subexpression elimination",
            "2": "the standard pipeline: inlining, global value numbering, scheduling, vectorisation; GCC forms FMAs from here",
            "3": "-O2 plus aggressive inlining, loop unrolling and vectorisation",
            "s": "-O2 tuned for size", "z": "minimum size", "g": "debug-friendly -O1",
            "fast": "-O3 plus -ffast-math: value-changing algebra (reassociation) is allowed",
        }.get(lvl, "optimisation level " + lvl)
        return ("optimize", "Optimisation level", meaning)
    m = re.match(r"^-ffp-contract=(\w+)$", f)
    if m:
        return ("ir", "FP contraction", {
            "off": "never fuse: a*b+c rounds twice, exactly as the proof's ⊗ then ⊕ are written",
            "on": "fuse a*b+c within one source expression (one rounding instead of two)",
            "fast": "fuse a*b+c anywhere, even across statements"}.get(m.group(1), "contraction mode " + m.group(1)))
    if f in ("-ffast-math", "-funsafe-math-optimizations"):
        return ("optimize", "Algebraic simplification",
                "value-changing rewrites allowed: reassociation, reciprocals, no NaN/Inf/signed-zero guarantees"
                + (", and contraction becomes 'fast' under Clang" if fam == "clang" else ""))
    if f in ("-fassociative-math", "-fno-signed-zeros", "-ffinite-math-only", "-freciprocal-math", "-fno-math-errno"):
        return ("optimize", "Algebraic simplification", f[2:] + ": one of the -ffast-math relaxations")
    m = re.match(r"^-march=(.+)$", f) or re.match(r"^-mcpu=(.+)$", f)
    if m:
        a = m.group(1)
        has = "has FMA3, so a fused multiply-add instruction is available" if a in FMA_ARCHES else \
              "has no FMA unit (baseline x86-64): a*b+c cannot become one instruction" if a in NO_FMA_ARCHES else \
              "the host CPU's ISA" if a == "native" else "target ISA " + a
        return ("codegen", "Target ISA / instruction selection", "%s %s" % (a, has))
    if f in ("-mfma", "-mno-fma"):
        return ("codegen", "Target ISA / instruction selection", "FMA instructions " + ("enabled" if f == "-mfma" else "disabled"))
    m = re.match(r"^-mfpmath=(\w+)$", f)
    if m:
        return ("codegen", "Register class / excess precision", {
            "387": "x87 stack registers: intermediates carry 64-bit significands (80-bit format), not 53",
            "sse": "SSE2 scalar registers: every operation rounds to a 53-bit double"}.get(m.group(1), m.group(1)))
    m = re.match(r"^-fexcess-precision=(\w+)$", f)
    if m:
        return ("optimize", "Register class / excess precision",
                "fast: values may stay in 80-bit registers across operations instead of being rounded at each assignment"
                if m.group(1) == "fast" else "standard: excess precision is rounded away at assignments and casts")
    if f in ("-msse2", "-mavx", "-mavx2"):
        return ("codegen", "Target ISA / instruction selection", f[2:] + " instructions enabled")
    if f in ("-fPIC", "-fpic", "-fPIE", "-fpie"):
        return ("codegen", "Position-independent code", "addresses are RIP/GOT-relative so the code loads at any address (a shared library)")
    if f == "-shared":
        return ("link", "Shared-library linking", "the output is a shared library (.so/.dll/.dylib) that the Python oracle loads with ctypes")
    if f == "-c":
        return ("assemble", "Separate compilation", "stop after assembling: an object file, no linking")
    if f == "-S":
        return ("codegen", "Code generation", "stop after code generation: assembly text")
    if f == "-E":
        return ("preprocess", "Preprocessing", "stop after preprocessing")
    if f == "-emit-llvm":
        return ("ir", "IR generation", "write LLVM IR instead of machine code")
    m = re.match(r"^-D(\w+)(?:=(.*))?$", f)
    if m:
        name, val = m.group(1), m.group(2) if m.group(2) is not None else "1"
        known = MACROS.get(name, {})
        meaning = known.get(val) or known.get("*") or "macro substituted before parsing; can select #if branches"
        return ("preprocess", "Macro definition", "%s=%s: %s" % (name, val, meaning))
    if f.startswith("-U"):
        return ("preprocess", "Macro definition", f[2:] + " undefined")
    if f.startswith("-I") or f.startswith("-isystem"):
        return ("preprocess", "Header search path", "#include lookup also searches " + f[2:].strip())
    if f.startswith("-l"):
        lib = f[2:]
        what = {"mpfr": "MPFR (mpfr_log, mpfr_can_round ...): the correctly rounded log", "gmp": "GMP, MPFR's integer arithmetic",
                "m": "the C math library (log, floor, ldexp ...)"}.get(lib, lib)
        return ("link", "Symbol resolution", "undefined references resolved against lib%s: %s" % (lib, what))
    if f.startswith("-L"):
        return ("link", "Symbol resolution", "library search path " + f[2:])
    if f.startswith("-W") and not f.startswith("-Wl,") and not f.startswith("-Wa,"):
        return ("semantic", "Static diagnostics", f + ": warnings from semantic analysis")
    if f.startswith("-Wl,"):
        return ("link", "Linker option", f[4:])
    if f.startswith("-std="):
        return ("parse", "Language dialect", f[5:] + ("; ISO modes change GCC's default contraction to off" if fam == "gcc" else ""))
    if f.startswith("-fpass-plugin=") or f.startswith("-Xclang -load") or f.startswith("-Xclang -fpass-plugin"):
        return ("optimize", "Out-of-tree pass plugin",
                "loads an extra pass into the optimisation pipeline (here the dp-bound pass, tools/llvm/DpBound.cpp)")
    if f in ("-g", "-g3", "-ggdb"):
        return ("codegen", "Debug information", "DWARF/CodeView line and variable tables")
    if f.startswith("-fdump-") or f.startswith("-fsave-optimization-record"):
        return ("optimize", "Compiler dump", f)
    return None


def _opt_rank(opt):
    lvl = opt[2:] or "1"
    return {"0": 0, "g": 1, "1": 1, "2": 2, "s": 2, "z": 2, "3": 3, "fast": 3}.get(lvl, 2)


def fp_semantics(fam, flags, host=None):
    """What the flags do to floating point, and the predicted fate of a*b+c (snap_pre's cf + sl*ln(U))."""
    host = (host or platform.machine()).lower()
    opt, contract, src, fast, x87, excess, march, mfma, iso = "-O0", None, None, False, False, None, None, None, False
    for f in flags:
        if re.match(r"^-O\w*$", f):
            opt = f
            if f == "-Ofast":
                fast = True
                if fam == "clang":
                    contract, src = "fast", "-Ofast"
        elif f.startswith("-ffp-contract="):
            contract, src = f.split("=", 1)[1], f
        elif f in ("-ffast-math", "-funsafe-math-optimizations", "-fassociative-math"):
            fast = True
            if fam == "clang" and f == "-ffast-math":
                contract, src = "fast", f
        elif f == "-mfpmath=387":
            x87 = True
        elif f == "-mfpmath=sse":
            x87 = False
        elif f.startswith("-fexcess-precision="):
            excess = f.split("=", 1)[1]
        elif f.startswith("-march=") or f.startswith("-mcpu="):
            march = f.split("=", 1)[1]
        elif f in ("-mfma", "-mno-fma"):
            mfma = f == "-mfma"
        elif re.match(r"^-std=(c|iso)", f):
            iso = True
        elif re.match(r"^-std=gnu", f):
            iso = False
    if contract is None:
        contract = "off" if (fam == "gcc" and iso) else "fast" if fam == "gcc" else "on" if fam == "clang" else None
        src = "default for %s%s" % (fam, " (ISO C mode)" if iso else "") if contract else "unknown compiler"
    if mfma is not None:
        target_fma = mfma
    elif march:
        target_fma = True if march in FMA_ARCHES else False if march in NO_FMA_ARCHES else None
    else:
        target_fma = True if host in ("arm64", "aarch64") else False if host in ("x86_64", "amd64", "i386", "i686", "x86") else None
    fused, why = _predict(fam, opt, contract, target_fma, x87)
    return {"family": fam, "opt": opt, "contract": contract, "contract_src": src, "fast_math": fast, "x87": x87,
            "excess": excess, "march": march, "target_fma": target_fma, "fused": fused, "why": why}


def _predict(fam, opt, contract, target_fma, x87):
    if x87:
        return False, "x87 has no fused multiply-add; the multiply and add run in 80-bit registers instead (excess precision)"
    if contract == "off":
        return False, "-ffp-contract=off forbids fusing: every multiply and add rounds separately"
    if target_fma is False:
        return False, "the target ISA has no FMA instruction (baseline x86-64), so nothing can be fused; -march=x86-64-v3 or -mfma enables it"
    if fam == "clang" and contract in ("on", "fast"):
        if target_fma is None:
            return None, "Clang marks a*b+c as llvm.fmuladd in the front end; whether it becomes one instruction depends on the host CPU"
        return True, ("Clang marks a*b+c as llvm.fmuladd while generating IR, so it fuses at every -O level, -O0 included "
                      "(measured, docs/11-ledger.md)")
    if fam == "gcc" and contract == "fast":
        if _opt_rank(opt) < 2:
            return False, "GCC forms FMAs in its late widening_mul GIMPLE pass, which first fuses at -O2 (measured at %s: docs/11-ledger.md)" % opt
        if target_fma is None:
            return None, "GCC fuses from -O2 when the CPU has FMA; -march=native depends on the host"
        return True, "GCC's widening_mul pass turns a*b+c into .FMA at -O2 and above (measured, docs/11-ledger.md)"
    return None, "not measured for this compiler and mode in this project; use the IR & assembly view to see what was emitted"


def fp_verdicts(fp, defines):
    """The signed-error criterion's reading of this build, quoting where the project measured it."""
    v = []
    if fp["fused"] is True:
        v.append({"level": "safe", "concept": "FP contraction",
                  "text": "Fusing removes a rounding, so the fused result is never further from exact than the unfused one: "
                          "it lands inside the (1+η)² envelope and Theorem 1 holds (200,000 draws, 0 worse).",
                  "ref": "docs/12-refutation-and-pivot.md"})
    elif fp["contract"] == "off":
        v.append({"level": "note", "concept": "FP contraction",
                  "text": "The reference build: each ⊗ and ⊕ rounds separately, exactly as the proof writes them.",
                  "ref": "docs/11-ledger.md"})
    if fp["fast_math"]:
        v.append({"level": "unsafe", "concept": "Algebraic simplification",
                  "text": "Reassociation changes snap_sum's summation order. The proof treats f(D) as exact, so no assumption covers "
                          "it; the oracle finds atom boundaries that move (2 of 16).",
                  "ref": "docs/30-criterion-validation.md"})
    if fp["x87"]:
        v.append({"level": "note", "concept": "Register class / excess precision",
                  "text": "The criterion predicted x87 excess precision unsafe; measured, it is never worse than SSE2 and is safe "
                          "(9.14% of values perturbed, 0 of 16 boundaries moved).",
                  "ref": "docs/30-criterion-validation.md"})
    ln = defines.get("LN_MODE")
    if ln == "1":
        v.append({"level": "unsafe", "concept": "Macro definition",
                  "text": "Double rounding (MPFR 118 bits, then 53) violates assumption #2's single correct rounding. Structural only: "
                          "0 of 20,000 values changed and realized ε is unchanged.",
                  "ref": "docs/30-criterion-validation.md"})
    elif ln == "2":
        v.append({"level": "unsafe", "concept": "Macro definition",
                  "text": "libm log is not correctly rounded, so assumption #2 does not hold (7 of 20,000 values moved); the snap "
                          "absorbs it and realized ε is unchanged.",
                  "ref": "docs/30-criterion-validation.md"})
    if any(k.startswith("SNAP_INJECT") and defines[k] not in ("0", "") for k in defines):
        v.append({"level": "note", "concept": "Macro definition",
                  "text": "Worst-case error deliberately injected at the envelope's edge, to show ZivSnap's output does not move.",
                  "ref": "docs/60-certified-snapping.md"})
    return v


SRC_EXT = (".c", ".cc", ".cpp", ".cxx")
OBJ_EXT = (".o", ".obj", ".a", ".lib", ".so", ".dll", ".dylib")
LIB_EXT = (".so", ".dll", ".dylib")
_TWO_TOKEN = {"-o", "-D", "-U", "-I", "-L", "-l", "-include", "-isystem", "-x", "-MF", "-MT", "-Xclang", "-mllvm", "-Xlinker", "-target"}


def analyze_compile(tokens, cwd=None, family_of=None):
    cc = tokens[0]
    fam = (family_of or compiler_family)(cc)
    flags, sources, asm, objects, out = [], [], [], [], None
    i = 1
    while i < len(tokens):
        t = tokens[i]
        if t in _TWO_TOKEN and i + 1 < len(tokens):
            nxt = tokens[i + 1]
            if t == "-o":
                out = nxt
            else:
                flags.append(t + nxt if t in ("-D", "-U", "-I", "-L", "-l") else t + " " + nxt)
            i += 2; continue
        if t.startswith("-"):
            flags.append(t)
        elif t.lower().endswith(SRC_EXT):
            sources.append(t)
        elif t.endswith((".s", ".S")):
            asm.append(t)
        elif t.lower().endswith(OBJ_EXT):
            objects.append(t)
        else:
            objects.append(t)
        i += 1
    stop = "preprocess" if "-E" in flags else "semantic" if "-fsyntax-only" in flags else \
           ("ir" if "-emit-llvm" in flags else "codegen") if "-S" in flags else "assemble" if "-c" in flags else "link"
    if sources:
        active = STAGE_IDS[:STAGE_IDS.index(stop) + 1]
    elif asm:
        active = [s for s in ("preprocess", "assemble", "link") if STAGE_IDS.index(s) <= STAGE_IDS.index(stop)
                  and (s != "preprocess" or any(a.endswith(".S") for a in asm))]
    else:
        active = ["link"] if stop == "link" else []
    defines, undefs = {}, []
    for f in flags:
        m = re.match(r"^-D(\w+)(?:=(.*))?$", f)
        if m:
            defines[m.group(1)] = m.group(2) if m.group(2) is not None else "1"
        elif f.startswith("-U"):
            undefs.append(f[2:])
    fp = fp_semantics(fam, flags)
    rows, concepts = [], {}
    for f in flags:
        info = flag_info(f, fam)
        rows.append({"flag": f, "stage": info[0] if info else None, "concept": info[1] if info else None,
                     "meaning": info[2] if info else ""})
        if info:
            concepts.setdefault(info[1], info[0])
    if active and "ir" in active:
        concepts.setdefault("FP contraction", "ir")
    libs = [f[2:] for f in flags if f.startswith("-l")]
    out_eff = out or (None if stop == "link" and not sources else _default_out(sources, stop))
    kind_word = {"preprocess": "Preprocess", "semantic": "Check", "ir": "Compile to IR", "codegen": "Compile to assembly",
                 "assemble": "Compile", "link": "Compile + link" if (sources or asm) else "Link"}[stop]
    ins = [Path(s).name for s in sources + asm + objects]
    title = "%s: %s%s" % (kind_word, ", ".join(ins[:3]) + (" +%d" % (len(ins) - 3) if len(ins) > 3 else ""),
                          " -> " + Path(out_eff).name if out_eff else "")
    symbols = []
    base = Path(native_path(cwd)) if cwd else ROOT
    for s in sources[:4]:
        p = Path(s) if Path(s).is_absolute() else base / s
        if p.is_file():
            symbols.append(source_symbols(p, defines, undefs, shown=s))
    stages = [{"id": s, "label": lbl, "active": s in active, "detail": _stage_detail(s, fam, flags, fp, defines, libs, out_eff, sources)}
              for s, lbl in STAGES]
    return {"kind": "compile", "title": title, "tool": Path(cc).name, "cc": cc, "family": fam, "sources": sources + asm,
            "inputs": objects, "output": out_eff, "stop": stop, "stages": stages, "flags": rows, "defines": defines,
            "undefs": undefs, "libs": libs, "fp": fp, "verdicts": fp_verdicts(fp, defines) if sources else [],
            "concepts": sorted(concepts), "symbols": symbols}


def _default_out(sources, stop):
    if not sources:
        return None
    stem = Path(sources[0]).stem
    return {"assemble": stem + ".o", "codegen": stem + ".s", "ir": stem + ".ll"}.get(stop)


def _stage_detail(stage, fam, flags, fp, defines, libs, out, sources):
    if stage == "preprocess":
        d = ", ".join("%s=%s" % kv for kv in defines.items())
        return "Expands #include and macros, and keeps only the active #if branches" + ("; defined here: " + d if d else "") + "."
    if stage == "parse":
        return "Lexing and parsing turn %s into an abstract syntax tree." % (", ".join(Path(s).name for s in sources) or "the input")
    if stage == "semantic":
        w = [f for f in flags if f.startswith("-W") and not f.startswith("-Wl,")]
        return "Types are checked and the symbol table is built" + (" (" + " ".join(w) + " warnings)" if w else "") + "."
    if stage == "ir":
        if fam == "clang":
            return ("Lowered to LLVM IR. With -ffp-contract=%s Clang already writes a*b+c as llvm.fmuladd here, before any "
                    "optimisation pass." % fp["contract"]) if fp["contract"] in ("on", "fast") else \
                   "Lowered to LLVM IR as separate fmul and fadd (contraction off)."
        return "Lowered to GENERIC, then GIMPLE in SSA form; a*b+c is still a separate multiply and add."
    if stage == "optimize":
        s = "%s pass pipeline" % fp["opt"]
        if fam == "gcc":
            s += "; the widening_mul pass forms .FMA from a*b+c" + (" (runs at this level)" if _opt_rank(fp["opt"]) >= 2 and fp["contract"] == "fast" else " (not at this level / mode)")
        if fp["fast_math"]:
            s += "; fast-math lets passes reassociate and vectorise reductions"
        if any(f.startswith("-fpass-plugin=") for f in flags):
            s += "; the dp-bound plugin pass checks each tagged expression's rounding count"
        return s + "."
    if stage == "codegen":
        tgt = fp["march"] or ("host default (%s)" % platform.machine())
        s = "Instruction selection for %s, register allocation, scheduling. " % tgt
        if fp["x87"]:
            return s + "x87 stack instructions (fld/fmul/fadd/fstp) at 80-bit precision."
        if fp["fused"] is True:
            return s + "The fused multiply-add becomes one vfmadd…sd / fmadd instruction: one rounding."
        if fp["fused"] is False:
            return s + "a*b+c stays a separate multiply and add: two roundings."
        return s
    if stage == "assemble":
        return "The assembler encodes the instructions into an object file."
    if stage == "link":
        return "Symbol resolution%s; writes %s." % (" against " + ", ".join("-l" + l for l in libs) if libs else "", out or "the output")
    return ""


def analyze_part(part, cwd=None, family_of=None):
    toks = tokenize(part)
    env, reads, writes, toks = _strip_env_and_redirects(toks)
    if not toks:
        return {"kind": "other", "title": part[:80], "env": env}
    prog, base = toks[0], Path(toks[0]).name.lower()
    base = base[:-4] if base.endswith(".exe") else base
    io = {"env": env, "reads": reads, "writes": writes}
    if base in ("make", "gmake", "mingw32-make"):
        d, targets, overrides, i = None, [], [], 1
        while i < len(toks):
            t = toks[i]
            if t == "-C" and i + 1 < len(toks):
                d = toks[i + 1]; i += 2; continue
            if t.startswith("-"):
                i += 1; continue
            (overrides if "=" in t else targets).append(t); i += 1
        return {"kind": "submake", "title": "Sub-make: make %s%s" % (" ".join(targets) or "(default goal)", " in " + d if d else ""),
                "dir": d, "targets": targets, "overrides": overrides, "concepts": ["Recursive make"], **io}
    if _is_compiler(base):
        a = analyze_compile(toks, cwd, family_of)
        a.update(io)
        return a
    if re.match(r"^(python\d*(\.\d+)?w?|py|uv)$", base):
        args = toks[1:]
        if base == "uv":     # uv run [--python X] [--with Y] script.py ...
            while args and (args[0] in ("run",) or args[0].startswith("-")):
                skip = args[0] in ("--python", "--with", "-p")
                args = args[2:] if skip else args[1:]
        if len(args) >= 2 and args[0] == "-m" and args[1] == "unittest":
            start = args[args.index("-s") + 1] if "-s" in args[:-1] else "."
            pat = args[args.index("-p") + 1] if "-p" in args[:-1] else "test*.py"
            base_dir = Path(native_path(cwd)) if cwd else ROOT
            files = sorted(p.name for p in (base_dir / start).glob(pat)) if (base_dir / start).is_dir() else []
            return {"kind": "tests", "title": "Python tests: %s" % (pat if len(files) != 1 else files[0]), "pattern": pat,
                    "dir": start, "files": files, "concepts": ["Unit testing"], **io}
        script = next((a for a in args if not a.startswith("-")), None)
        if script:
            base_dir = Path(native_path(cwd)) if cwd else ROOT
            desc = describe_file(base_dir / script)
            kind = "checker" if script.endswith("dp-fp-check") else "script"
            concepts = ["Signed-error criterion (checker)"] if kind == "checker" else []
            return {"kind": kind, "title": ("dp-fp-check: " if kind == "checker" else "Python: ") + rel(script),
                    "script": script, "desc": desc, "args": args[args.index(script) + 1:], "concepts": concepts, **io}
        return {"kind": "script", "title": "Python " + " ".join(args)[:60], **io}
    if base in ("sh", "bash") and len(toks) > 1 and not toks[1].startswith("-"):
        base_dir = Path(native_path(cwd)) if cwd else ROOT
        return {"kind": "script", "title": "Shell script: " + toks[1], "script": toks[1],
                "desc": describe_file(base_dir / toks[1]), "args": toks[2:], **io}
    if base == "node":
        return {"kind": "script", "title": "Node: " + " ".join(toks[1:2]), **io}
    if "/" in prog.replace("\\", "/") and (".build" in prog or prog.startswith("./") or prog.endswith(".exe")):
        return {"kind": "run", "title": "Run compiled program: " + Path(prog).name, "program": prog,
                "concepts": ["Execution of the compiled program"], **io}
    if base in ("echo", "printf"):
        return {"kind": "print", "title": "Print: " + " ".join(toks[1:])[:70], **io}
    if base == "rm":
        return {"kind": "clean", "title": "Delete: " + " ".join(t for t in toks[1:] if not t.startswith("-")), **io}
    if base in ("mkdir", "cp", "mv", "touch", "ln"):
        return {"kind": "fs", "title": "%s %s" % (base, " ".join(t for t in toks[1:] if not t.startswith("-"))), **io}
    if base in ("uname", "brew", "command", "which", "llvm-config", "cygpath", "sw_vers", "xcrun"):
        return {"kind": "query", "title": "Query: " + " ".join(toks)[:70], **io}
    if base in ("grep", "awk", "sed", "tr", "tail", "head", "read", "sort", "cut", "wc", "cat", "[", "test", "diff", "tee"):
        return {"kind": "text", "title": "Text processing: " + base, **io}
    return {"kind": "other", "title": " ".join(toks)[:80], **io}


_PRIORITY = ["compile", "tests", "checker", "run", "submake", "script", "clean", "fs", "text", "print", "query", "other"]


def analyze(cmd, cwd=None, family_of=None):
    """One recipe line -> {kind, title, parts: [...], concepts: [...]}. Never raises: an unreadable line is 'other'."""
    try:
        parts = [analyze_part(p, cwd, family_of) for p in split_commands(cmd)]
    except Exception as e:      # the monitor must never break the run it watches
        return {"kind": "other", "title": cmd[:80], "parts": [], "concepts": [], "error": repr(e)}
    if not parts:
        return {"kind": "other", "title": cmd[:80] or "(empty)", "parts": [], "concepts": []}
    top = min(parts, key=lambda p: _PRIORITY.index(p["kind"]) if p["kind"] in _PRIORITY else 99)
    same = [p for p in parts if p["kind"] == top["kind"]]
    title = top["title"] + (" (+%d more)" % (len(same) - 1) if len(same) > 1 else "")
    concepts = []
    for p in parts:
        for c in p.get("concepts", []):
            if c not in concepts:
                concepts.append(c)
    return {"kind": top["kind"], "title": title, "parts": parts, "concepts": concepts}


# ---- source-level symbols ---------------------------------------------------------------------------------------

_KEYWORDS = {"if", "for", "while", "switch", "return", "sizeof", "else"}


def _strip_comments(text):
    """Comments and string contents blanked, line structure kept."""
    out, i, n = [], 0, len(text)
    while i < n:
        if text.startswith("/*", i):
            j = text.find("*/", i + 2); j = n if j < 0 else j + 2
            out.append(re.sub(r"[^\n]", " ", text[i:j])); i = j
        elif text.startswith("//", i):
            j = text.find("\n", i); j = n if j < 0 else j
            out.append(" " * (j - i)); i = j
        elif text[i] == '"':
            j = i + 1
            while j < n and text[j] != '"' and text[j] != "\n":
                j += 2 if text[j] == "\\" else 1
            out.append('"' + " " * max(0, min(j, n) - i - 1) + ('"' if j < n and text[j] == '"' else "")); i = j + 1
        else:
            out.append(text[i]); i += 1
    return "".join(out)


def _eval_cond(expr, macros):
    """Value of a #if expression with the macros known so far; unknown identifiers are 0, as cpp does."""
    e = re.sub(r"defined\s*\(\s*(\w+)\s*\)|defined\s+(\w+)", lambda m: "1" if (m.group(1) or m.group(2)) in macros else "0", expr)

    def ident(m):
        v = macros.get(m.group(0))
        if v is None:
            return "0"
        v = v.strip()
        return v if re.fullmatch(r"-?\d+", v or "") else ("1" if v == "" else "0")
    e = re.sub(r"\b[A-Za-z_]\w*\b", ident, e)
    e = re.sub(r"(\d+)[uUlL]+\b", r"\1", e).replace("&&", " and ").replace("||", " or ")
    e = re.sub(r"!(?!=)", " not ", e)
    try:
        node = ast.parse(e.strip(), mode="eval")
        ok = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not, ast.USub, ast.UAdd, ast.Compare,
              ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Constant, ast.BinOp, ast.Add, ast.Sub, ast.Mult)
        if all(isinstance(x, ok) for x in ast.walk(node)):
            return bool(eval(compile(node, "<cpp>", "eval"), {"__builtins__": {}}, {}))
    except (SyntaxError, ValueError, ZeroDivisionError, TypeError):
        pass
    return None


def _functions(text, rawlines):
    """Function definitions in preprocessed, comment-free text: whatever precedes a top-level '{' and looks like
    `type name(params)`. Signatures may span lines; bodies may sit on the same line."""
    funcs, depth, start, cur = [], 0, 0, None
    for i, c in enumerate(text):
        if c == "{":
            if depth == 0:
                head = text[start:i]
                m = re.search(r"\b([A-Za-z_]\w*)\s*\(([^()]*)\)\s*$", head)
                if m and m.group(1) not in _KEYWORDS and "=" not in head and \
                   re.search(r"(?:\w\s+\**|\*)\s*$", head[:m.start(1)]) and not re.search(r"\b(struct|union|enum)\s*$", head[:m.start(1)]):
                    line = text.count("\n", 0, start + m.start(1)) + 1
                    sig = " ".join(head.split())
                    cur = {"name": m.group(1), "line": line, "static": bool(re.match(r"\s*static\b", head)), "signature": sig}
            depth += 1
        elif c == "}":
            depth = max(0, depth - 1)
            if depth == 0:
                if cur:
                    cur["end"] = text.count("\n", 0, i) + 1
                    funcs.append(cur)
                cur, start = None, i + 1
        elif c == ";" and depth == 0:
            start = i + 1
    return funcs


def source_symbols(path, defines=None, undefs=(), shown=None):
    """Functions, project macros, which #if branches this build compiles, and the a*b+c expressions a compiler may fuse."""
    defines = dict(defines or {})
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {"file": shown or str(path), "error": "unreadable"}
    text = _strip_comments(raw)
    lines, rawlines = text.split("\n"), raw.split("\n")
    macros = {k: v for k, v in defines.items() if k not in undefs}
    defs, conds, stack, active = [], [], [], []
    live = lambda: all(s["live"] for s in stack)
    for n, line in enumerate(lines, 1):
        s = line.strip()
        m = re.match(r"^#\s*(if|ifdef|ifndef|elif|else|endif|define|undef)\b\s*(.*)$", s)
        active.append(line if (not m and not s.startswith("#") and live()) else "")
        if m:
            d, rest = m.group(1), m.group(2).strip()
            if d in ("if", "ifdef", "ifndef"):
                outer = live()
                val = _eval_cond(rest, macros) if d == "if" else (rest.split()[0] in macros) if d == "ifdef" else (rest.split()[0] not in macros)
                stack.append({"live": bool(outer and val), "taken": bool(val), "outer": outer})
                conds.append({"line": n, "directive": "#%s %s" % (d, rest), "active": bool(outer and val), "known": val is not None})
            elif d == "elif" and stack:
                top = stack[-1]
                val = (not top["taken"]) and _eval_cond(rest, macros)
                top["live"] = bool(top["outer"] and val); top["taken"] = top["taken"] or bool(val)
                conds.append({"line": n, "directive": "#elif " + rest, "active": top["live"], "known": True})
            elif d == "else" and stack:
                top = stack[-1]
                top["live"] = bool(top["outer"] and not top["taken"]); top["taken"] = True
                conds.append({"line": n, "directive": "#else", "active": top["live"], "known": True})
            elif d == "endif" and stack:
                stack.pop()
            elif d == "define" and live():
                dm = re.match(r"^(\w+)(\([^)]*\))?\s*(.*)$", rest)
                if dm:
                    name = dm.group(1)
                    by_flag = name in defines
                    if not by_flag:
                        macros[name] = dm.group(3)
                    defs.append({"name": name, "line": n, "value": dm.group(3).strip() if not dm.group(2) else dm.group(2) + " " + dm.group(3).strip(),
                                 "effective": defines[name] if by_flag else dm.group(3).strip(), "overridden": by_flag,
                                 "meaning": (MACROS.get(name, {}).get(defines.get(name, dm.group(3).strip()))
                                             or MACROS.get(name, {}).get("*", ""))})
            elif d == "define":
                # a default the command line replaced: `#ifndef LN_MODE / #define LN_MODE 0` with -DLN_MODE=1
                dm = re.match(r"^(\w+)\s*(.*)$", rest)
                if dm and dm.group(1) in defines and all(x["name"] != dm.group(1) for x in defs):
                    name = dm.group(1)
                    defs.append({"name": name, "line": n, "value": dm.group(2).strip(), "effective": defines[name],
                                 "overridden": True, "meaning": MACROS.get(name, {}).get(defines[name]) or MACROS.get(name, {}).get("*", "")})
            elif d == "undef" and live():
                macros.pop(rest.split()[0] if rest else "", None)
    funcs = _functions("\n".join(active), rawlines)
    fpx = []
    for f in funcs:
        for n in range(f["line"], f["end"] + 1):
            s = active[n - 1].strip()
            if "*" in s and re.search(r"[^+]\+[^+=]|[^-]-[^-=>]", s) and re.search(r"[\w)\]]\s*\*\s*[\w(]", s) \
               and not s.startswith("for") and len(fpx) < 16:
                fpx.append({"line": n, "function": f["name"], "text": rawlines[n - 1].strip()[:160]})
    project = [d for d in defs if d["name"] in MACROS or d["overridden"]]
    for k, v in defines.items():
        if k not in {d["name"] for d in defs}:
            project.append({"name": k, "line": None, "value": None, "effective": v, "overridden": True,
                            "meaning": MACROS.get(k, {}).get(v) or MACROS.get(k, {}).get("*", "")})
    return {"file": shown or rel(path), "functions": funcs, "macros": project, "all_macros": len(defs),
            "conditionals": conds, "fp_exprs": fpx}


# ---- make variables ---------------------------------------------------------------------------------------------

def parse_make_db(text):
    """`make -p` output -> the variables the Makefiles and the command line set, values expanded."""
    lines = text.splitlines()
    out, table, seen = [], {}, set()
    for i, l in enumerate(lines[:-1]):
        m = re.match(r"^# (?:makefile \(from '([^']+)', line (\d+)\)|(command line)|(override)|(default|environment|automatic)\b.*)\s*$", l)
        if not m:
            continue
        v = re.match(r"^([A-Za-z_.][\w.-]*)\s*(:{1,3}=|\+=|\?=|!=|=)\s?(.*)$", lines[i + 1])
        if not v or v.group(1) in seen:
            continue
        seen.add(v.group(1))
        table[v.group(1)] = v.group(3)
        if m.group(5) or v.group(1) in ("MAKEFILE_LIST", ".SHELLFLAGS", "SHELL", "MAKEFLAGS"):
            continue        # every variable is known for expansion; only the project's own are listed
        origin = "command line" if m.group(3) else "override" if m.group(4) else "%s:%s" % (m.group(1), m.group(2))
        out.append({"name": v.group(1), "raw": v.group(3), "flavor": "simple" if v.group(2).startswith(":") else "recursive",
                    "origin": origin})
    for x in out:
        x["value"] = expand(x["raw"], table) if x["flavor"] == "recursive" else x["raw"].strip()
    return sorted(out, key=lambda x: x["name"])


def expand(value, table, depth=0):
    """Expand $(NAME) / ${NAME} as make does: a known variable's value, an undefined one to nothing. Function calls
    such as $(if ...) are left as written; make evaluates them where the variable is used."""
    if depth > 12:
        return value

    def sub(m):
        name = m.group(1) or m.group(2)
        return expand(table[name], table, depth + 1) if name in table else ""
    return re.sub(r"\$\(([A-Za-z_][\w.-]*)\)|\$\{([A-Za-z_][\w.-]*)\}", sub, value).strip()


def make_vars(make, cwd, overrides=(), env=None, timeout=60):
    """The Makefile's variables as this run sees them. -n with a target that does not exist: nothing executes
    except the Makefile's own $(shell ...) calls, which run on every invocation anyway."""
    try:
        r = subprocess.run([make, "-pnr", "-f", "Makefile", ".__fma_monitor_vars__", *overrides], cwd=str(cwd),
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"error": str(e), "vars": []}
    return {"vars": parse_make_db(r.stdout)}


def make_tags_targets(make):
    """.SHELLFLAGS (and so the per-line target tag) exists from GNU make 3.82."""
    try:
        r = subprocess.run([make, "--version"], capture_output=True, text=True, errors="replace", timeout=10)
        m = re.search(r"GNU Make (\d+)\.(\d+)", r.stdout)
        return bool(m) and (int(m.group(1)), int(m.group(2))) >= (3, 82)
    except (OSError, subprocess.TimeoutExpired):
        return False


def make_command(make, target, trace_shell=None, tagged=True, overrides=()):
    cmd = [make, target]
    if trace_shell:
        cmd.append("SHELL=" + trace_shell)
        if tagged:
            cmd.append(SHELLFLAGS)
    return cmd + list(overrides)


# ---- the event stream -------------------------------------------------------------------------------------------

_TEST_RX = re.compile(r"^(.*?) \.\.\. (ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)\s*$")
_TEST_PENDING = re.compile(r"^(test\w*) \(([\w.]+)\)(?: \.\.\. )?$")


def new_run_id(target, now=None):
    return "%s-%s" % (time.strftime("%Y%m%d-%H%M%S", time.localtime(now)), re.sub(r"[^\w.-]", "_", target)[:40])


class Monitor:
    """Turns the merged output of a traced make into events. Feed it every line; nothing it does can raise into
    the caller's run loop (see feed)."""

    def __init__(self, target, compiler="default", command="", tagged=True, clock=time.monotonic, family_of=None,
                 sink=None, run_id=None, cc_id=None, wall=time.time):
        self.target, self.compiler, self.command, self.tagged = target, compiler, command, tagged
        self.clock, self.family_of, self.sink, self.cc_id = clock, family_of, sink, cc_id
        self.run_id = run_id or new_run_id(target, wall())
        self.wall0, self.t0 = wall(), clock()
        self.steps, self.state, self.stack, self.events = {}, {}, [], []
        self.n, self.done = 0, False
        self.errors = []

    def _t(self):
        return round(self.clock() - self.t0, 3)

    def _emit(self, ev):
        self.events.append(ev)
        if self.sink:
            try:
                self.sink(ev)
            except Exception as e:      # a broken listener must not stop the run
                self.errors.append(repr(e))
        return ev

    def start(self, vars=None, extra=None):
        ev = {"type": "run", "run": self.run_id, "target": self.target, "compiler": self.compiler, "command": self.command,
              "cc_id": self.cc_id, "started": self.wall0, "trace": self.tagged is not None, "tagged": bool(self.tagged),
              "host": "%s %s" % (platform.system(), platform.machine()), "vars": (vars or {}).get("vars", []),
              "vars_error": (vars or {}).get("error")}
        ev.update(extra or {})
        return self._emit(ev)

    def feed(self, line):
        """One line of make's merged stdout/stderr -> the events it produces."""
        try:
            line = line.rstrip("\r\n")
            mk = parse_marker(line)
            if mk is None:
                return [self._line(line)]
            return [self._begin(mk)] if mk["m"] == "B" else self._end(mk)
        except Exception as e:
            self.errors.append(repr(e))
            return [self._emit({"type": "line", "step": None, "text": line})]

    def _begin(self, mk):
        self.n += 1
        parent = self.stack[-1] if self.stack else None
        cwd_native = native_path(mk["cwd"])
        kind = "recipe" if (mk["target"] or not self.tagged) else "shell-fn"
        # make level from the structure, not $MAKELEVEL: under an outer make (make monitor, or the tests inside make
        # reproduce) the inherited value shifts $(shell) calls and recipe lines by different amounts
        level = 0 if not parent else parent["level"] + any(p["kind"] == "submake" for p in parent["a"]["parts"])
        st = {"type": "begin", "id": self.n, "parent": parent["id"] if parent else None, "depth": len(self.stack),
              "pid": mk["pid"], "level": level, "target": mk["target"] or None,
              "kind": kind, "cwd": rel(cwd_native), "cmd": mk["cmd"], "t": self._t(),
              "a": analyze(mk["cmd"], cwd_native, self.family_of)}
        self.steps[st["id"]] = st
        self.state[st["id"]] = {"out": [], "nlines": 0, "tests": {}, "test_list": [], "pending": None, "ran": None,
                                "summary": None, "checks": None, "t": st["t"], "cwd_native": cwd_native}
        self.stack.append(st)
        return self._emit(st)

    def _end(self, mk):
        idx = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i]["pid"] == mk["pid"]), None)
        if idx is None:
            return []
        evs = []
        while len(self.stack) > idx + 1:      # anything still open inside it ended without telling us
            evs.append(self._close(self.stack.pop(), None))
        evs.append(self._close(self.stack.pop(), mk["rc"]))
        return evs

    def _close(self, st, rc):
        s = self.state[st["id"]]
        t = self._t()
        ev = {"type": "end", "id": st["id"], "rc": rc, "t": t, "dur": round(t - s["t"], 3),
              "status": "ok" if rc == 0 else "lost" if rc is None else "fail", "nlines": s["nlines"],
              "tail": s["out"][-8:], "tests": dict(s["tests"]), "ran": s["ran"], "summary": s["summary"],
              "checks": s["checks"], "test_list": s["test_list"][:600]}
        return self._emit(ev)

    def _line(self, text):
        st = self.stack[-1] if self.stack else None
        if st:
            s = self.state[st["id"]]
            s["nlines"] += 1
            s["out"].append(text)
            if len(s["out"]) > OUT_KEEP:
                del s["out"][:len(s["out"]) - OUT_KEEP]
            self._parse_result(s, text)
        return self._emit({"type": "line", "step": st["id"] if st else None, "text": text})

    @staticmethod
    def _parse_result(s, text):
        def record(name, status):
            key = "ok" if status == "ok" else "fail" if status == "FAIL" else "error" if status == "ERROR" else \
                  "skip" if status.startswith("skipped") else "other"
            s["tests"][key] = s["tests"].get(key, 0) + 1
            s["test_list"].append([name.strip(), key])
        m = _TEST_RX.match(text)
        if m:
            name = m.group(1)
            if s["pending"] and not re.match(r"^test\w* \(", name):   # "test_x (m.C.test_x)\nDocstring ... ok"
                name = s["pending"]
            record(name, m.group(2)); s["pending"] = None; return
        m = _TEST_PENDING.match(text)
        if m:
            s["pending"] = "%s (%s)" % (m.group(1), m.group(2)); return
        if s["pending"] and text.strip() in ("ok", "FAIL", "ERROR"):
            record(s["pending"], text.strip()); s["pending"] = None; return
        m = re.match(r"^Ran (\d+) tests? in ([\d.]+)s", text)
        if m:
            s["ran"] = int(m.group(1)); return
        m = re.match(r"^(OK|FAILED)\b(.*)$", text.strip())
        if m and s["ran"] is not None:
            s["summary"] = text.strip(); return
        m = re.match(r"^(\d+) checks, (\d+) failures", text.strip())
        if m:
            s["checks"] = {"checks": int(m.group(1)), "failures": int(m.group(2))}

    def finish(self, rc):
        if self.done:
            return []
        evs = [self._close(self.stack.pop(), None) for _ in range(len(self.stack))]
        ends = [e for e in self.events if e["type"] == "end"]
        begins = [e for e in self.events if e["type"] == "begin"]
        recipes = [b for b in begins if b["kind"] == "recipe"]
        tests = {}
        for e in ends:
            for k, v in e["tests"].items():
                tests[k] = tests.get(k, 0) + v
        summary = {"steps": len(begins), "recipes": len(recipes), "shell_fns": len(begins) - len(recipes),
                   "compiles": sum(1 for b in begins for p in b["a"]["parts"] if p["kind"] == "compile"),
                   "tests": tests, "ran": sum(e["ran"] or 0 for e in ends),
                   "failed": sorted(e["id"] for e in ends if e["status"] == "fail" and self.steps[e["id"]]["kind"] == "recipe"),
                   "concepts": self.concept_counts(), "monitor_errors": self.errors[:5]}
        evs.append(self._emit({"type": "done", "rc": rc, "t": self._t(), "summary": summary}))
        self.done = True
        return evs

    def concept_counts(self):
        c = {}
        for st in self.steps.values():
            for name in st["a"].get("concepts", []):
                c[name] = c.get(name, 0) + 1
        return c

    def built_libraries(self):
        """(path, step id) for each snapping-mechanism shared library this run built that still exists."""
        out = []
        for st in self.steps.values():
            for p in st["a"].get("parts", []):
                if p["kind"] != "compile" or not p.get("output") or not p["output"].endswith(LIB_EXT):
                    continue
                if not any(Path(s).name in ("snapping.c",) for s in p["sources"]):
                    continue
                path = Path(p["output"]) if Path(p["output"]).is_absolute() else Path(self.state[st["id"]]["cwd_native"]) / p["output"]
                if path.is_file() and all(str(path) != o[0] for o in out):
                    out.append((str(path), st["id"]))
        return out

    def submake_dirs(self):
        """(dir, overrides) for each `make -C dir` this run descended into."""
        seen, out = set(), []
        for st in self.steps.values():
            for p in st["a"].get("parts", []):
                if p["kind"] == "submake" and p.get("dir"):
                    d = Path(self.state[st["id"]]["cwd_native"]) / p["dir"]
                    key = (str(d), tuple(p["overrides"]))
                    if key not in seen and (d / "Makefile").is_file():
                        seen.add(key); out.append((d, p["overrides"]))
        return out

    def after_run(self, make=None, env=None, python=sys.executable):
        """Sub-make variables and binary probes. Runs after make has exited and while the caller still owns .build/,
        so a library is never loaded while a build may overwrite it (Windows locks a loaded DLL)."""
        for d, ov in self.submake_dirs():
            v = make_vars(make, d, ov, env=env) if make else {"vars": []}
            self._emit({"type": "vars", "dir": rel(d), "vars": v.get("vars", []), "error": v.get("error")})
        libs = self.built_libraries()
        if libs:
            res = run_probe([p for p, _ in libs], python=python, env=env)
            by_path = {r.get("lib"): r for r in res.get("libs", [])}
            for path, sid in libs:
                r = by_path.get(path) or {"lib": path, "error": res.get("error", "no result")}
                self._emit({"type": "probe", "step": sid, "lib": rel(path), "params": res.get("params"), **{k: v for k, v in r.items() if k != "lib"}})


class Recorder:
    """Writes a run's events as JSON lines, one file per run, and keeps the newest KEEP_RUNS."""

    def __init__(self, run_id, folder=None):
        self.folder = Path(folder or RUNS)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / (run_id + ".jsonl")
        self.f = open(self.path, "w", encoding="utf-8")
        runs = sorted(self.folder.glob("*.jsonl"))
        for old in runs[:-KEEP_RUNS]:
            try:
                old.unlink()
            except OSError:
                pass

    def write(self, ev):
        if self.f.closed:
            return
        self.f.write(json.dumps(ev, ensure_ascii=False) + "\n")
        self.f.flush()
        if ev.get("type") == "done":
            self.f.close()

    def close(self):
        if not self.f.closed:
            self.f.close()


class LiveHub:
    """Fans the current run's events out to any number of live viewers. A viewer that connects mid-run, or after it,
    is first sent the run so far; a new run restarts every viewer from its first event."""

    def __init__(self):
        self.cond = threading.Condition()
        self.events, self.serial = [], 0

    def publish(self, ev):
        with self.cond:
            if ev.get("type") == "run":
                self.events, self.serial = [], self.serial + 1
            self.events.append(ev)
            self.cond.notify_all()

    def follow(self, keepalive=15.0):
        """Yields events forever; None every `keepalive` seconds of silence, so the caller can detect a closed client.
        A viewer still behind when the next run starts finishes the old run first (publish starts a new list, so the
        old one stays intact for it), and only then moves on."""
        cur, serial, i = None, None, 0
        while True:
            with self.cond:
                if cur is None or (i >= len(cur) and serial != self.serial):
                    cur, serial, i = self.events, self.serial, 0
                if i >= len(cur):
                    self.cond.wait(keepalive)
                    if i >= len(cur) and serial != self.serial:
                        cur, serial, i = self.events, self.serial, 0
                batch = cur[i:]
                i += len(batch)
            if not batch:
                yield None
            for ev in batch:
                yield ev


def run_path(run_id, folder=None):
    if not re.fullmatch(r"\w[\w.-]*", run_id or ""):      # a file name in the runs folder, never a path
        raise ValueError("bad run id")
    p = Path(folder or RUNS) / (run_id + ".jsonl")
    if not p.is_file():
        raise FileNotFoundError(run_id)
    return p


def load_run(run_id, folder=None):
    evs = []
    with open(run_path(run_id, folder), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    evs.append(json.loads(line))
                except ValueError:
                    pass       # a run interrupted mid-write leaves a partial last line
    return evs


def list_runs(folder=None):
    out = []
    for p in sorted(Path(folder or RUNS).glob("*.jsonl"), reverse=True):
        try:
            with open(p, encoding="utf-8") as f:
                first = json.loads(f.readline() or "{}")
                last = None
                for line in f:
                    if line.startswith('{"type": "done"'):
                        last = json.loads(line)
            out.append({"id": p.stem, "target": first.get("target"), "compiler": first.get("compiler"),
                        "started": first.get("started"), "rc": last.get("rc") if last else None,
                        "finished": last is not None, "steps": (last or {}).get("summary", {}).get("steps"),
                        "secs": (last or {}).get("t")})
        except (OSError, ValueError):
            continue
    return out


def find_step(events, step):
    b = next((e for e in events if e.get("type") == "begin" and e.get("id") == step), None)
    if not b:
        raise KeyError("no step %s" % step)
    return b


# ---- exact values through the mechanism -------------------------------------------------------------------------

def _fma(a, b, c):
    """a*b+c with one rounding, from exact rationals (float(Fraction) rounds correctly). Not math.fma: MSYS2's
    MinGW CPython 3.14 returns a wrong math.fma on about a quarter of random inputs drawn from [-4, 4]."""
    return float(F(a) * F(b) + F(c))


def ln_cr(u):
    """Correctly rounded natural log: 60 significant digits, then one rounding to double."""
    with localcontext() as ctx:
        ctx.prec = 60
        return float(F(Decimal(u).ln()))


def snap_lambda_for(lam):
    m, e = math.frexp(lam)
    return lam if m == 0.5 else math.ldexp(1.0, e)


def snap_round(x, lam_pow2):
    q = x / lam_pow2
    if not (abs(q) < 2.0 ** 52):
        return lam_pow2 * q
    fl = float(math.floor(q))
    frac = q - fl
    return lam_pow2 * (fl + 1.0 if frac >= 0.5 else fl)


def clamp(x, B):
    return -B if x < -B else (B if x > B else x)


def _dec(fr, digits=34):
    with localcontext() as ctx:
        ctx.prec = digits
        return str(Decimal(fr.numerator) / Decimal(fr.denominator))


def _ulps(err, ref):
    u = math.ulp(float(ref)) if ref else math.ulp(0.0)
    return float(err / F(u))


def _val(x):
    return {"repr": repr(x), "hex": float.hex(x)}


def validate(f, B, lam, S, U):
    vals = {"f": f, "B": B, "lambda": lam, "U": U}
    for k, v in vals.items():
        if not isinstance(v, float) or not math.isfinite(v):
            return "%s must be a finite number" % k
    if not B > 0:
        return "B must be positive"
    if not lam > 0:
        return "lambda must be positive"
    if not 0.0 < U < 1.0:
        return "U must be in (0, 1)"
    if S not in (1, -1):
        return "S must be +1 or -1"
    return None


def walk(f, B, lam, S, U):
    """snap_mechanism(f) step by step (spec numbering, docs/10-spec.md), unfused and fused, every value exact."""
    err = validate(f, B, lam, S, U)
    if err:
        return {"error": err}
    cf = clamp(f, B)
    sl = float(S) * lam
    L = ln_cr(U)
    L_libm = math.log(U)
    exact_p = F(sl) * F(L)
    p = float(exact_p)
    exact_y = F(cf) + exact_p
    yu = cf + p
    yf = _fma(sl, L, cf)
    eu, ef = F(yu) - exact_y, F(yf) - exact_y
    Lam = snap_lambda_for(lam)
    ru, rf = snap_round(yu, Lam), snap_round(yf, Lam)
    ou, of = clamp(ru, B), clamp(rf, B)
    flags = []
    if not lam < B:
        flags.append("lambda >= B (Theorem 1 needs lambda < B)")
    if not B < math.ldexp(lam, 46):
        flags.append("B >= 2^46 * lambda (Theorem 1's range)")
    rows = [
        {"n": "#6", "op": "cf = clamp_B(f)", "rounding": "exact", "concept": "clamp is exact and 1-Lipschitz",
         "value": _val(cf)},
        {"n": "#3", "op": "sl = S ⊗ λ", "rounding": "exact (S = ±1 flips a sign bit)", "concept": "exact multiply",
         "value": _val(sl)},
        {"n": "#2", "op": "L = LN(U)", "rounding": "1 correct rounding", "concept": "correctly rounded log (assumption #2)",
         "value": _val(L), "note": "libm log(U) = %r (%s)" % (L_libm, "same" if L_libm == L else
                                                             "differs by %.0f ulp" % _ulps(F(L_libm) - F(L), L))},
        {"n": "#4", "op": "p = sl ⊗ L", "rounding": "1 rounding (unfused build)", "concept": "the multiply contraction removes",
         "unfused": _val(p), "fused": None, "exact": _dec(exact_p), "err_ulps": _ulps(F(p) - exact_p, exact_p)},
        {"n": "#5", "op": "y = cf ⊕ p", "rounding": "unfused: 2 roundings in all · fused: fma(sl, L, cf), 1 rounding",
         "concept": "FP contraction", "unfused": _val(yu), "fused": _val(yf), "exact": _dec(exact_y),
         "differs": yu != yf},
        {"n": "Λ", "op": "Λ = smallest power of two ≥ λ", "rounding": "exact (frexp)", "concept": "snap grid", "value": _val(Lam)},
        {"n": "#7", "op": "r = ⌊y⌉_Λ (ties to +∞)", "rounding": "exact", "concept": "snap to the grid", "unfused": _val(ru),
         "fused": _val(rf), "differs": ru != rf},
        {"n": "#8", "op": "out = clamp_B(r)", "rounding": "exact", "concept": "published output", "unfused": _val(ou),
         "fused": _val(of), "differs": ou != of},
    ]
    return {"inputs": {"f": f, "B": B, "lambda": lam, "S": S, "U": U}, "rows": rows, "Lambda": Lam,
            "contraction": {"exact": _dec(exact_y), "unfused": _val(yu), "fused": _val(yf),
                            "err_unfused": _dec(eu, 6), "err_fused": _dec(ef, 6),
                            "err_unfused_ulps": _ulps(eu, exact_y), "err_fused_ulps": _ulps(ef, exact_y),
                            "pre_differs": yu != yf, "out_differs": ou != of,
                            "fused_not_worse": abs(ef) <= abs(eu), "fused_strictly_better": abs(ef) < abs(eu)},
            "param_flags": flags}


def find_witnesses(f, B, lam, S, n=1, seed=1, limit=20000):
    """Draws U where contraction changes the pre-snap value (about 1 in 7 at the defaults), deterministically."""
    rnd, out, tries = random.Random(seed), [], 0
    cf, sl = clamp(f, B), float(S) * lam
    while len(out) < n and tries < limit:
        tries += 1
        U = rnd.random()
        if U <= 0.0:
            continue
        L = ln_cr(U)
        if cf + sl * L != _fma(sl, L, cf):
            out.append(U)
    return out, tries


# ---- the compiled binary's values -------------------------------------------------------------------------------

def _load_lib(path):
    import ctypes
    sys.path.insert(0, str(ROOT / "tools"))
    from oracle.probe import _enable_dependency_lookup
    _enable_dependency_lookup()
    lib = ctypes.CDLL(str(path))
    d, i = ctypes.c_double, ctypes.c_int
    for name, res, args in (("snap_pre", d, [d, d, d, i, d]), ("ln_cr", d, [d]),
                            ("snap_mechanism", d, [d, d, d, d, i, d]), ("snap_lambda_for", d, [d])):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = res, args
    return lib


def probe_libs(paths, f=1.0, B=1000.0, lam=10.0, S=1, n=4, seed=11):
    """Call each compiled library on draws where fused and unfused arithmetic disagree, and say which one it ran.
    lambda must not be a power of two: then sl*L is exact and fusing cannot change anything (signed_error.py uses 10)."""
    us, _ = find_witnesses(f, B, lam, S, n=n, seed=seed)
    cf, sl = clamp(f, B), float(S) * lam
    out = []
    for path in paths:
        r = {"lib": path}
        try:
            lib = _load_lib(path)
        except AttributeError:
            r["skipped"] = "exports no snap_pre (a different mechanism)"
            out.append(r); continue
        except (OSError, ImportError) as e:
            r["error"] = "could not load: %s" % e
            out.append(r); continue
        draws, kinds = [], []
        Lam = lib.snap_lambda_for(lam)
        for U in us:
            L = lib.ln_cr(U)
            pre = lib.snap_pre(f, B, lam, S, U)
            yu, yf = cf + sl * L, _fma(sl, L, cf)
            kind = "both" if pre == yu == yf else "fused" if pre == yf else "unfused" if pre == yu else "neither"
            kinds.append(kind)
            draws.append({"U": U, "ln": _val(L), "ln_cr": L == ln_cr(U), "pre": _val(pre), "unfused": _val(yu),
                          "fused": _val(yf), "matches": kind, "out": _val(lib.snap_mechanism(f, B, lam, Lam, S, U)),
                          "out_expected": _val(clamp(snap_round(yf if kind == "fused" else yu, Lam), B))})
        k = set(kinds)
        r.update({"draws": draws, "verdict": kinds[0] if len(k) == 1 else "mixed" if k else "no draws"})
        out.append(r)
    return {"params": {"f": f, "B": B, "lambda": lam, "S": S}, "libs": out}


def snapping_libraries(folder=ROOT / ".build"):
    """The snapping-mechanism libraries now in .build, by the Makefile's names (never dpbound, the LLVM plugin)."""
    return sorted(str(p) for p in Path(folder).glob("*")
                  if p.suffix in LIB_EXT and p.name.startswith(("libsnap", "libzs_", "sum_")))


def run_probe(paths, python=sys.executable, env=None, timeout=120, **params):
    """probe_libs in a child process, so no library stays loaded (and, on Windows, locked) in the caller."""
    args = [python, str(Path(__file__).resolve()), "probe", "--json"]
    for k, v in params.items():
        args += ["--" + k, repr(v) if isinstance(v, float) else str(v)]
    try:
        r = subprocess.run(args + list(paths), capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, env=env, cwd=str(ROOT))
        return json.loads(r.stdout)
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        return {"error": "probe failed: %s" % (e,), "libs": []}


# ---- codegen: what the compiler really emitted ------------------------------------------------------------------

_DROP_ALONE = {"-c", "-S", "-E", "-shared", "-emit-llvm", "-fsyntax-only"}


def codegen_args(tokens):
    """The compile command's flags for re-emitting one source as IR and assembly: no output, no link inputs."""
    cc, keep, sources, i = tokens[0], [], [], 1
    while i < len(tokens):
        t = tokens[i]
        if t in ("-o", "-MF", "-MT", "-Xlinker") and i + 1 < len(tokens):
            i += 2; continue
        if t in _TWO_TOKEN and i + 1 < len(tokens):
            if t not in ("-L", "-l"):
                keep += [t, tokens[i + 1]]
            i += 2; continue
        if t in _DROP_ALONE or t.startswith(("-l", "-L", "-Wl,", "-fpass-plugin=", "-M")):
            i += 1; continue
        if t.startswith("-"):
            keep.append(t)
        elif t.lower().endswith(SRC_EXT):
            sources.append(t)
        i += 1
    return cc, keep, sources


def extract_asm(text, fn):
    lines = text.splitlines()
    start = next((i for i, l in enumerate(lines) if re.match(r"^_?%s:" % re.escape(fn), l)), None)
    if start is None:
        return ""
    body = []
    for l in lines[start:]:
        body.append(l)
        if re.match(r"^\s*\.(seh_endproc|cfi_endproc)\b", l) or re.match(r"^\s*\.size\s+_?%s\s*," % re.escape(fn), l):
            break
        if len(body) > 1 and re.match(r"^[A-Za-z_][\w$]*:", l) and not l.startswith(("L", ".L")):
            body.pop(); break
    keep = [l for l in body if not re.match(r"^\s*\.(seh_|cfi_|p2align|loc\b|file\b|def\b|scl\b|type\b|endef\b|section\b|globl\b)", l)]
    return "\n".join(keep)


def extract_ir(text, fn):
    m = re.search(r"^define [^\n]*@%s\(.*?^\}" % re.escape(fn), text, re.M | re.S)
    return m.group(0) if m else ""


def extract_gimple(text, fn):
    m = re.search(r"^;; Function %s \(.*?(?=^;; Function |\Z)" % re.escape(fn), text, re.M | re.S)
    if not m:
        return ""
    return "\n".join(l for l in m.group(0).splitlines() if not l.startswith("Removing basic block")).strip()


def asm_ops(text):
    body = "\n".join(l.split("#")[0] for l in text.splitlines() if not l.strip().endswith(":"))
    words = re.findall(r"^\s+([a-z][a-z0-9.]*)", body, re.M)
    fused = [w for w in words if re.fullmatch(r"v?fn?m(add|sub)\w*", w)]
    mul = [w for w in words if re.fullmatch(r"v?mul[sp]d|fmul[a-z]*", w)]
    add = [w for w in words if re.fullmatch(r"v?(add|sub)[sp]d|fadd[a-z]*|fsub[a-z]*", w)]
    x87 = [w for w in words if re.fullmatch(r"fld[a-z]*|fstp?[a-z]*", w)]
    return {"fused": fused, "mul": mul, "add": add, "x87": bool(x87)}


def ir_ops(text):
    flags = set()
    for m in re.findall(r"= f(?:mul|add|sub|div)\s+((?:(?:fast|reassoc|contract|nnan|ninf|nsz|arcp|afn)\s+)+)", text):
        flags.update(m.split())
    return {"fmuladd": len(re.findall(r"@llvm\.fmuladd\.", text)), "fma": len(re.findall(r"@llvm\.fma\.", text)),
            "fmul": len(re.findall(r"= fmul\b", text)), "fadd": len(re.findall(r"= f(?:add|sub)\b", text)),
            "flags": sorted(flags)}


def gimple_ops(text):
    return {"fma": len(re.findall(r"\.FN?M[AS]\s*\(", text)), "mul": len(re.findall(r"= \S+ \* \S+;", text)),
            "add": len(re.findall(r"= \S+ [+-] \S+;", text))}


def codegen_verdict(fam, asm, ir):
    a = asm_ops(asm)
    out = {"fused": bool(a["fused"]), "asm_ops": a}
    if fam == "clang":
        o = ir_ops(ir)
        out["ir_ops"] = o
        if a["fused"]:
            out["text"] = ("Contraction applied. The front end wrote a*b+c as llvm.fmuladd (%d in IR); instruction selection "
                           "turned it into %s: one rounding instead of two." % (o["fmuladd"] + o["fma"], ", ".join(sorted(set(a["fused"])))))
        elif o["fmuladd"]:
            out["text"] = ("The IR allows contraction (llvm.fmuladd) but the target has no FMA instruction, so the back end "
                           "split it back into a multiply and an add: two roundings.")
        else:
            out["text"] = "No contraction: the IR has separate fmul and fadd and the assembly a separate multiply and add."
        if any(fl in o["flags"] for fl in ("fast", "reassoc")):
            out["text"] += " The IR operations carry reassociation flags (%s): passes may reorder them." % " ".join(o["flags"])
    else:
        o = gimple_ops(ir)
        out["ir_ops"] = o
        if a["fused"]:
            out["text"] = ("Contraction applied. GCC's widening_mul pass formed .FMA in GIMPLE (%d); instruction selection "
                           "emitted %s: one rounding instead of two." % (o["fma"], ", ".join(sorted(set(a["fused"])))))
        else:
            out["text"] = "No contraction: GIMPLE keeps a separate multiply and add%s." % (
                " and the x87 unit computes them in 80-bit registers" if a["x87"] else "")
    if a["x87"]:
        out["text"] += " x87 instructions present: intermediates live in 80-bit registers (excess precision)."
    return out


def codegen(cmd, cwd=None, fn=None, env=None, family_of=None, timeout=120):
    """Compile one step's source again with its own flags and show the function as source, IR and assembly."""
    parts = [tokenize(p) for p in split_commands(cmd)]
    parts = [_strip_env_and_redirects(t)[3] for t in parts]
    toks = next((t for t in parts if t and _is_compiler(Path(t[0]).name.lower().removesuffix(".exe"))), None)
    if not toks:
        return {"error": "this step does not run a C compiler"}
    cc, flags, sources = codegen_args(toks)
    if not sources:
        return {"error": "this step compiles no C source (it only links)"}
    base = Path(native_path(cwd)) if cwd else ROOT
    syms = {s: source_symbols(base / s, analyze_compile(toks, cwd, family_of)["defines"]) for s in sources}
    if fn and not re.fullmatch(r"[A-Za-z_]\w*", fn):
        return {"error": "bad function name"}
    if not fn:
        for s in sources:
            names = [x["name"] for x in syms[s].get("functions", [])]
            fn = "snap_pre" if "snap_pre" in names else (syms[s]["fp_exprs"][0]["function"] if syms[s].get("fp_exprs") else None)
            if fn:
                break
    src = next((s for s in sources if fn in [x["name"] for x in syms[s].get("functions", [])]), sources[0])
    fam = (family_of or compiler_family)(cc)
    res = {"compiler": cc, "family": fam, "flags": flags, "source": src, "fn": fn, "errors": [],
           "functions": [x["name"] for x in syms[src].get("functions", [])]}
    info = next((x for x in syms[src].get("functions", []) if x["name"] == fn), None)
    if info:
        lines = (base / src).read_text(encoding="utf-8", errors="ignore").split("\n")
        res["src_lines"] = [{"n": k + 1, "text": lines[k]} for k in range(info["line"] - 1, min(len(lines), info["end"]))]
        res["fp_exprs"] = [x for x in syms[src].get("fp_exprs", []) if x["function"] == fn]
    with tempfile.TemporaryDirectory(prefix="fma-monitor-") as td:
        exe = native_path(cc)
        srcpath = str(base / src)
        asm_file, ir_file = os.path.join(td, "out.s"), os.path.join(td, "out.ir")
        jobs = [("asm", [exe, *flags, "-S", "-o", asm_file, srcpath])]
        if fam == "clang":
            jobs.append(("ir", [exe, *flags, "-S", "-emit-llvm", "-o", ir_file, srcpath]))
        else:
            jobs.append(("ir", [exe, *flags, "-S", "-o", os.path.join(td, "g.s"), "-fdump-tree-optimized=" + ir_file, srcpath]))
        for name, args in jobs:
            try:
                r = subprocess.run(args, cwd=str(base), capture_output=True, text=True, errors="replace", timeout=timeout, env=env)
                if r.returncode != 0:
                    res["errors"].append("%s: exit %d: %s" % (name, r.returncode, r.stderr.strip()[-600:]))
            except (OSError, subprocess.TimeoutExpired) as e:
                res["errors"].append("%s: %s" % (name, e))
        asm = Path(asm_file).read_text(errors="replace") if os.path.exists(asm_file) else ""
        ir = Path(ir_file).read_text(errors="replace") if os.path.exists(ir_file) else ""
    res["asm"] = extract_asm(asm, fn) if fn else ""
    res["ir"] = (extract_ir(ir, fn) if fam == "clang" else extract_gimple(ir, fn)) if fn else ""
    res["ir_kind"] = "LLVM IR" if fam == "clang" else "GIMPLE (after the last tree pass)"
    if fn and not res["asm"] and not res["errors"]:
        res["errors"].append("function %s not found in the assembly (inlined away or not compiled in this build)" % fn)
    res["verdict"] = codegen_verdict(fam, res["asm"], res["ir"])
    res["command"] = " ".join([cc, *flags, "-S", src])
    return res


# ---- linked symbols ---------------------------------------------------------------------------------------------

_MATH = {"log", "exp", "floor", "ceil", "ldexp", "frexp", "nextafter", "fabs", "cos", "sin", "sqrt", "fma", "pow", "rint"}


def nm_symbols(path, functions=(), timeout=60):
    """Which of the project's functions a built file defines, and what it leaves for the linker or loader to resolve."""
    nm = shutil.which("nm") or shutil.which("llvm-nm")
    if not nm:
        return {"error": "no nm or llvm-nm on PATH"}
    try:
        r = subprocess.run([nm, "-g", str(path)], capture_output=True, text=True, errors="replace", timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"error": str(e)}
    if r.returncode != 0:
        return {"error": r.stderr.strip()[-400:] or "nm failed"}
    strip_us = platform.system() == "Darwin"
    defined, imports, dlls, total = set(), set(), set(), 0
    for line in r.stdout.splitlines():
        m = re.match(r"^\s*([0-9a-fA-F]+)?\s+([A-Za-z])\s+(\S+)$", line)
        if not m:
            continue
        total += 1
        typ, name = m.group(2), m.group(3)
        if strip_us and name.startswith("_"):
            name = name[1:]
        dm = re.match(r"^(?:_head_)?(\w+?)_dll(?:_iname)?$", name)
        if dm and typ in "Ii":
            dlls.add(re.sub(r"_(\d+)$", r"-\1", dm.group(1)) + ".dll"); continue
        if name.startswith("__imp_"):
            imports.add(name[6:]); continue
        if typ == "U":
            imports.add(name)
        elif name in functions:
            defined.add(name)
    groups = {}
    for name in sorted(imports):
        g = "MPFR (-lmpfr)" if name.startswith("mpfr_") else "GMP (-lgmp)" if name.startswith(("__gmp", "gmp")) else \
            "libm / C runtime math" if name in _MATH else "C runtime / system"
        groups.setdefault(g, []).append(name)
    return {"tool": Path(nm).name, "defined": sorted(defined), "missing": sorted(set(functions) - defined - {f for f in functions if f.startswith("_")}),
            "imports": groups, "dlls": sorted(dlls), "total": total}


def step_symbols(begin):
    """nm view for the file a recorded step produced."""
    a = begin["a"]
    comp = next((p for p in a.get("parts", []) if p["kind"] == "compile" and p.get("output")), None)
    if not comp:
        return {"error": "this step produces no linked file"}
    path = (Path(step_cwd(begin)) / comp["output"]).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError:
        return {"error": "output is outside the repository"}
    if not path.is_file():
        return {"error": "%s no longer exists (a later step or `make clean` removed it)" % rel(path)}
    funcs = [f["name"] for s in comp.get("symbols", []) for f in s.get("functions", []) if not f["static"]]
    statics = [f["name"] for s in comp.get("symbols", []) for f in s.get("functions", []) if f["static"]]
    r = nm_symbols(path, funcs)
    r.update({"file": rel(path), "static": statics,
              "note": "static functions have internal linkage: they are not in the exported symbol table (and may be inlined)."})
    return r


def step_cwd(begin):
    c = begin.get("cwd") or "."
    return str(ROOT if c == "." else (Path(c) if Path(c).is_absolute() else ROOT / c))


# ---- CLI --------------------------------------------------------------------------------------------------------

class Printer:
    """Human-readable live view of the events, ASCII only (any console code page)."""

    ASCII = str.maketrans({"⊗": "(x)", "⊕": "(+)", "η": "eta", "ε": "eps", "λ": "lambda", "Λ": "Lambda", "²": "^2",
                           "≥": ">=", "≤": "<=", "→": "->", "…": "...", "·": "-", "⌊": "[", "⌉": "]", "∞": "inf", "±": "+-"})

    def __init__(self, out=sys.stdout, all_steps=False, output=False):
        self.out, self.all, self.output = out, all_steps, output
        self.begins = {}
        self.utf8 = "utf" in (getattr(out, "encoding", None) or "").lower()

    def w(self, s):
        self.out.write((s if self.utf8 else s.translate(self.ASCII)) + "\n"); self.out.flush()

    def __call__(self, ev):
        t = ev["type"]
        if t == "run":
            self.w("== monitor: make %s  [%s]  run %s" % (ev["target"], ev["compiler"], ev["run"]))
            if not ev.get("trace"):
                self.w("   (step trace unavailable: needs a POSIX sh and GNU make)")
        elif t == "begin":
            self.begins[ev["id"]] = ev
            if ev["kind"] != "recipe" and not self.all:
                return
            ind = "  " * ev["depth"]
            self.w("%s> [%d] %s%s" % (ind, ev["id"], ("make " + ev["target"] + ": ") if ev["target"] else "", ev["a"]["title"]))
            for p in ev["a"].get("parts", []):
                if p["kind"] == "compile":
                    act = [s["label"] for s in p["stages"] if s["active"]]
                    fp = p["fp"]
                    fused = {True: "fused (predicted)", False: "not fused", None: "undetermined"}[fp["fused"]]
                    self.w("%s    stages : %s" % (ind, " -> ".join(act)))
                    self.w("%s    fp     : %s, contract=%s (%s), a*b+c %s" % (ind, fp["opt"], fp["contract"], fp["contract_src"], fused))
                    if p["defines"]:
                        self.w("%s    macros : %s" % (ind, " ".join("%s=%s" % kv for kv in p["defines"].items())))
                    for v in p["verdicts"]:
                        self.w("%s    %-6s : %s" % (ind, v["level"], v["text"][:110]))
        elif t == "line":
            if self.output:
                b = self.begins.get(ev["step"])
                self.w("%s    | %s" % ("  " * (b["depth"] if b else 0), ev["text"]))
        elif t == "end":
            b = self.begins.get(ev["id"], {})
            if b.get("kind") != "recipe" and not self.all:
                return
            ind = "  " * b.get("depth", 0)
            extra = []
            if ev.get("ran") is not None:
                extra.append("%d tests: %s" % (ev["ran"], ev.get("summary") or ""))
            elif ev.get("tests"):
                extra.append(" ".join("%s=%d" % kv for kv in ev["tests"].items()))
            if ev.get("checks"):
                extra.append("%(checks)d checks, %(failures)d failures" % ev["checks"])
            st = "ok" if ev["status"] == "ok" else "FAIL exit %s" % ev["rc"] if ev["status"] == "fail" else "lost"
            self.w("%s  < [%d] %s %.2fs %s" % (ind, ev["id"], st, ev["dur"], "  ".join(extra)))
        elif t == "probe":
            if ev.get("error"):
                self.w("   probe %s: %s" % (ev["lib"], ev["error"]))
            else:
                self.w("   probe %s: snap_pre computed %s" % (ev["lib"], ev.get("verdict")))
        elif t == "vars":
            self.w("   vars of %s: %d" % (ev["dir"], len(ev["vars"])))
        elif t == "done":
            s = ev["summary"]
            tests = "ran %d" % s["ran"] + ("".join(" %s=%d" % kv for kv in s["tests"].items()) if s["tests"] else "")
            self.w("== done: exit %s in %.1fs | %d recipe lines, %d $(shell) calls, %d compiles | tests %s | failed steps %s"
                   % (ev["rc"], ev["t"], s["recipes"], s["shell_fns"], s["compiles"], tests, s["failed"] or "none"))


def cli_run(args):
    sys.path.insert(0, str(ROOT / "tools"))
    import plat
    make = args.make or plat.make_program()
    ts = plat.trace_shell(ROOT, make)
    tagged = bool(ts) and make_tags_targets(make)
    # launched by `make monitor`, the outer make's MAKEFLAGS/MAKELEVEL would make this one a sub-make of it
    env = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL", "MAKEOVERRIDES")}
    env.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    cmd = make_command(make, args.target, ts, tagged, args.vars)
    gcc = next((v.split("=", 1)[1] for v in args.vars if v.startswith("GCC=")), "default")
    rec = Recorder(new_run_id(args.target), folder=args.runs)
    printer = Printer(all_steps=args.all, output=args.output)

    def sink(ev):
        rec.write(ev); printer(ev)
    mon = Monitor(args.target, compiler=gcc, command=" ".join(cmd), tagged=tagged if ts else None, sink=sink,
                  run_id=rec.path.stem)
    mon.start(make_vars(make, ROOT, args.vars, env=env))
    rc = None
    try:
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", env=env)
        for line in p.stdout:
            mon.feed(line)
        rc = p.wait()
        mon.after_run(make, env)
    except KeyboardInterrupt:
        rc = 130
    finally:
        mon.finish(rc)
        rec.close()
    printer.w("   recorded: %s" % rel(rec.path))
    return rc if isinstance(rc, int) else 1


def cli_show(args):
    runs = list_runs(args.runs)
    if not runs:
        print("no recorded runs in %s" % rel(args.runs or RUNS)); return 1
    rid = args.run or runs[0]["id"]
    evs = load_run(rid, args.runs)
    if args.step is not None:
        b = find_step(evs, args.step)
        e = next((x for x in evs if x.get("type") == "end" and x.get("id") == args.step), {})
        print(json.dumps({"begin": b, "end": e, "output": [x["text"] for x in evs if x.get("type") == "line" and x.get("step") == args.step]},
                         indent=1, ensure_ascii=False))
        return 0
    pr = Printer(all_steps=args.all, output=args.output)
    for ev in evs:
        pr(ev)
    return 0


def cli_values(args):
    if args.find:
        us, tries = find_witnesses(args.f, args.B, args.lam, args.S, n=1, seed=args.seed)
        if not us:
            print("no draw found in %d tries" % tries); return 1
        args.U = us[0]
        print("draw %d (seed %d) changes the pre-snap value: U = %r" % (tries, args.seed, args.U))
    r = walk(args.f, args.B, args.lam, args.S, args.U)
    if "error" in r:
        print("error:", r["error"]); return 2
    if args.json:
        print(json.dumps(r, indent=1, ensure_ascii=False)); return 0
    for row in r["rows"]:
        if "value" in row:
            v = "%-24s %s" % (row["value"]["repr"], row["value"]["hex"])
        else:
            v = "unfused %-22s fused %s" % (row["unfused"]["repr"], row["fused"]["repr"] if row.get("fused") else "(not formed)")
        print("%-3s %-30s %s   [%s]" % (row["n"], row["op"], v, row["rounding"]))
    c = r["contraction"]
    print("exact cf + sl*L = %s" % c["exact"])
    print("error unfused %+.3f ulp, fused %+.3f ulp -> fused %s" % (c["err_unfused_ulps"], c["err_fused_ulps"],
          "never worse" if c["fused_not_worse"] else "WORSE"))
    print("published output differs: %s" % c["out_differs"])
    return 0


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a make target under the monitor")
    r.add_argument("target"); r.add_argument("vars", nargs="*", help="make variable overrides, e.g. GCC=clang")
    r.add_argument("--make"); r.add_argument("--all", action="store_true", help="also show $(shell ...) calls")
    r.add_argument("--output", action="store_true", help="also print each step's output")
    s = sub.add_parser("show", help="print a recorded run")
    s.add_argument("run", nargs="?"); s.add_argument("--step", type=int)
    s.add_argument("--all", action="store_true"); s.add_argument("--output", action="store_true")
    sub.add_parser("list", help="recorded runs")
    v = sub.add_parser("values", help="walk snap_mechanism's spec steps with exact arithmetic")
    for k, d in (("--f", 1.0), ("--B", 1000.0), ("--lam", 10.0), ("--U", 0.4)):
        v.add_argument(k, type=float, default=d)
    v.add_argument("--S", type=int, default=1); v.add_argument("--find", action="store_true")
    v.add_argument("--seed", type=int, default=1); v.add_argument("--json", action="store_true")
    c = sub.add_parser("codegen", help="source -> IR -> assembly for one compile step of a recorded run")
    c.add_argument("run"); c.add_argument("step", type=int); c.add_argument("--fn")
    y = sub.add_parser("symbols", help="linked symbol table of the file a step produced")
    y.add_argument("run"); y.add_argument("step", type=int)
    p = sub.add_parser("probe", help=argparse.SUPPRESS)
    p.add_argument("libs", nargs="*"); p.add_argument("--json", action="store_true")
    for k, d in (("--f", 1.0), ("--B", 1000.0), ("--lam", 10.0)):
        p.add_argument(k, type=float, default=d)
    p.add_argument("--S", type=int, default=1)
    for x in (r, s, sub.choices["list"], c, y):
        x.add_argument("--runs", type=Path, default=None, help=argparse.SUPPRESS)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        return cli_run(a)
    if a.cmd == "show":
        return cli_show(a)
    if a.cmd == "list":
        for x in list_runs(a.runs):
            print("%-40s %-12s exit %-5s %s steps  %.1fs" % (x["id"], x["target"], x["rc"], x["steps"], x["secs"] or 0))
        return 0
    if a.cmd == "values":
        return cli_values(a)
    if a.cmd in ("codegen", "symbols"):
        b = find_step(load_run(a.run, a.runs), a.step)
        res = codegen(b["cmd"], step_cwd(b), a.fn) if a.cmd == "codegen" else step_symbols(b)
        print(json.dumps(res, indent=1, ensure_ascii=False))
        return 0 if "error" not in res else 1
    if a.cmd == "probe":
        print(json.dumps(probe_libs(a.libs, f=a.f, B=a.B, lam=a.lam, S=a.S)))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
