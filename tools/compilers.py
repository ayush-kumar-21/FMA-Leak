#!/usr/bin/env python3
"""Find every C compiler on this machine and say what each can do for this project.

    python3 tools/compilers.py            # table
    python3 tools/compilers.py --json

Discovery scans PATH plus the places toolchains install to (Homebrew, Xcode and
the Command Line Tools, /usr/lib/llvm-*, /opt/*, Nix, MSYS2, LLVM for Windows),
matches executable NAMES strictly (so `tccutil`, `gcc-ar`, `ccmake` and `clang-format`
are not mistaken for compilers), and de-duplicates by real path, because `cc`, `gcc`
and `clang` are often the same binary under three names.

It then actually USES each one rather than trusting its name:
  --version / -dumpmachine   what it really is. Apple's `gcc` is clang.
  compile + link + RUN       a program using MPFR, the project's dependency. A
                             cross-compiler compiles but its output cannot run here.
  -O2 -S on a*b+c            does it emit a fused multiply-add by default?
"""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plat  # noqa: E402

# Executable names that are C compilers. Strict on purpose: prefix triple, then the
# driver, then an optional version, and nothing else after it.
_DRIVER = re.compile(r"^(?:[\w.+]+(?:-[\w.+]+)*-)?(gcc|clang|cc)(?:-\d+(?:\.\d+)*)?$")
_OTHER = re.compile(r"^(tcc|icx|icc|nvc|emcc)(?:-\d+(?:\.\d+)*)?$")
_ZIG = re.compile(r"^zig$")
_NOT = re.compile(r"(?:^|-)(?:ar|nm|ranlib|format|tidy|cl|cpp|g\+\+|c\+\+)(?:-|$)")

_SNIPPET_FMA = "double f(double a, double b, double c) { return a * b + c; }\n"
_SNIPPET_MPFR = ('#include <mpfr.h>\n#include <stdio.h>\n'
                 'int main(void){ mpfr_t x; mpfr_init2(x, 64); mpfr_set_d(x, 2.0, MPFR_RNDN);\n'
                 '  mpfr_log(x, x, MPFR_RNDN); printf("%.6f\\n", mpfr_get_d(x, MPFR_RNDN));\n'
                 '  mpfr_clear(x); return 0; }\n')
_FUSED = re.compile(r"v?fn?m(?:add|sub)|fmla\b|fmadd|fmsub|\bfma\b", re.I)


def _dirs(extra=()):
    """PATH first (its order decides which `gcc` wins), then known install places."""
    try:
        home = Path.home()
    except (RuntimeError, KeyError):  # no resolvable home (some MSYS/CI shells): skip the home-relative places
        home = Path(os.devnull).parent / "no-home"
    out = []
    out += [d for d in os.environ.get("PATH", "").split(os.pathsep) if d]
    known = ["/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/opt/local/bin", "/snap/bin",
             "/Library/Developer/CommandLineTools/usr/bin", str(home / ".nix-profile/bin"),
             str(home / ".local/bin"), "/run/current-system/sw/bin",
             r"C:\msys64\mingw64\bin", r"C:\msys64\ucrt64\bin", r"C:\msys64\clang64\bin",
             r"C:\Program Files\LLVM\bin", r"C:\MinGW\bin"]
    import glob
    for pat in ("/usr/lib/llvm-*/bin", "/usr/lib/gcc*/bin", "/opt/*/bin", "/opt/*/*/bin",
                "/opt/homebrew/opt/*/bin", "/usr/local/opt/*/bin",
                "/Applications/Xcode*.app/Contents/Developer/Toolchains/*/usr/bin",
                "/Applications/Xcode*.app/Contents/Developer/usr/bin",
                "/opt/intel/oneapi/compiler/*/bin", "/opt/intel/oneapi/compiler/*/*/bin",
                "/opt/nvidia/hpc_sdk/*/*/compilers/bin"):
        known += glob.glob(pat)
    for d in list(extra) + known:
        if d and d not in out:
            out.append(str(d))
    return [d for d in out if os.path.isdir(d)]


def _candidates(dirs):
    """(name, path) for every executable whose name looks like a C compiler driver."""
    seen, found = set(), []
    for d in dirs:
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for n in names:
            base = n[:-4] if n.lower().endswith(".exe") else n
            if _NOT.search(base) and not _DRIVER.match(base):
                continue
            if not (_DRIVER.match(base) or _OTHER.match(base) or _ZIG.match(base)):
                continue
            p = os.path.join(d, n)
            if os.path.isfile(p) and os.access(p, os.X_OK) and p not in seen:
                seen.add(p)
                found.append((base, p))
    return found


def _run(cmd, cwd=None, timeout=15, env=None):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                           env={**os.environ, **env} if env else None)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired) as e:
        return 127, str(e)


def _sdk_env(vendor):
    """A clang binary called directly (not through the /usr/bin shim) has no default
    macOS SDK and cannot find <stdio.h>. The shim sets this itself; do the same."""
    if platform.system() != "Darwin" or os.environ.get("SDKROOT") or "clang" not in vendor.lower():
        return {}
    rc, out = _run(["xcrun", "--sdk", "macosx", "--show-sdk-path"], timeout=10)
    return {"SDKROOT": out.strip()} if rc == 0 and out.strip() else {}


def _first_error(out):
    for line in out.splitlines():
        if "error" in line.lower():
            return re.sub(r"^.*?error:\s*", "", line).strip()[:140]
    return out.strip().splitlines()[0][:140] if out.strip() else "unknown error"


def _fingerprint(cmd, vendor, path):
    """What toolchain this really is, so `cc`, `clang`, `gcc` and `llvm-gcc` that all
    forward to one install collapse into one entry. Clang reports its resource dir,
    GCC the libgcc it links; either differs between installs and not between names."""
    probe = ["-print-resource-dir"] if "clang" in vendor.lower() else ["-print-libgcc-file-name"]
    rc, out = _run(cmd + probe, timeout=10)
    return out.strip().splitlines()[0] if rc == 0 and out.strip() else os.path.realpath(path)


def _identify(cmd):
    """vendor, version, triple -- from the compiler's own mouth, not its file name."""
    rc, out = _run(cmd + ["--version"], timeout=10)
    first = out.strip().splitlines()[0] if out.strip() else ""
    low = out.lower()
    if rc != 0 and "zig" not in " ".join(cmd):
        return None
    if "apple clang" in low:                    vendor = "Apple clang"
    elif "intel(r) oneapi" in low or "icx" in low[:60]:  vendor = "Intel oneAPI"
    elif "icc (icc)" in low:                    vendor = "Intel ICC"
    elif "emscripten" in low:                   vendor = "Emscripten"
    elif "nvidia" in low or "nvc " in low[:20]: vendor = "NVIDIA HPC"
    elif "tcc version" in low:                  vendor = "TinyCC"
    elif "clang" in low:                        vendor = "clang"
    elif "gcc" in low or "free software foundation" in low: vendor = "GCC"
    else:                                       vendor = "unknown"
    m = re.search(r"(?:version\s+|\)\s+|^)(\d+(?:\.\d+){1,2})", first) or re.search(r"(\d+\.\d+(?:\.\d+)?)", first)
    version = m.group(1) if m else "?"
    _, tri = _run(cmd + ["-dumpmachine"], timeout=10)
    tri = tri.strip().splitlines()[0] if tri.strip() and " " not in tri.strip().splitlines()[0] else "unknown"
    return vendor, version, tri, first


def _mpfr_flags():
    """-I/-L for wherever mpfr.h lives, if it is not on the default search path."""
    prefixes = []
    brew = shutil.which("brew")
    if brew:
        rc, out = _run([brew, "--prefix"], timeout=10)
        if rc == 0 and out.strip():
            prefixes.append(out.strip().splitlines()[0])
    prefixes += ["/opt/homebrew", "/usr/local", "/opt/local", "/usr", r"C:\msys64\mingw64"]
    for p in prefixes:
        if os.path.isfile(os.path.join(p, "include", "mpfr.h")):
            return ["-I" + os.path.join(p, "include"), "-L" + os.path.join(p, "lib")]
    return []


def _probe(cmd, flags, env):
    """What this compiler can actually do here. Stops at the first stage that fails."""
    res = {"compiles": False, "links": False, "runs": False, "contracts": None,
           "contracts_with_fma_flag": None, "reason": ""}
    with tempfile.TemporaryDirectory(prefix="ccprobe-") as d:
        (Path(d) / "m.c").write_text(_SNIPPET_MPFR, encoding="utf-8")
        (Path(d) / "f.c").write_text(_SNIPPET_FMA, encoding="utf-8")
        exe = os.path.join(d, "m.exe" if os.name == "nt" else "m")
        rc, out = _run(cmd + ["-O2", "-c", "m.c", "-o", "m.o"] + flags, cwd=d, env=env)
        if rc != 0:
            res["reason"] = "cannot compile: " + _first_error(out) + (
                " -- install MPFR" if "mpfr.h" in out else "")
        else:
            res["compiles"] = True
            rc, out = _run(cmd + ["m.o", "-o", exe, "-lmpfr", "-lgmp", "-lm"] + flags, cwd=d, env=env)
            if rc != 0:
                res["reason"] = "compiles but cannot link: " + _first_error(out)
            else:
                res["links"] = True
                rc, out = _run([exe], cwd=d, env=env)
                if rc != 0 or not out.strip().startswith("0.693"):
                    res["reason"] = "its output cannot run on this machine (cross-compiler?)"
                else:
                    res["runs"] = True
        # The project's own question: does it fuse a*b+c by default at -O2?
        rc, _ = _run(cmd + ["-O2", "-S", "f.c", "-o", "f.s"], cwd=d, env=env)
        if rc == 0:
            res["contracts"] = bool(_FUSED.search((Path(d) / "f.s").read_text(errors="ignore")))
            if not res["contracts"]:
                rc, _ = _run(cmd + ["-O2", "-mfma", "-S", "f.c", "-o", "g.s"], cwd=d, env=env)
                if rc == 0:
                    res["contracts_with_fma_flag"] = bool(_FUSED.search((Path(d) / "g.s").read_text(errors="ignore")))
    return res


def _identify_item(item):
    names, path = item
    cmd = [path, "cc"] if names == "zig" else [path]
    ident = _identify(cmd)
    if ident is None:
        return None
    vendor, version, triple, banner = ident
    return {"names": names, "path": path, "cmd": cmd, "vendor": vendor, "version": version,
            "triple": triple, "banner": banner, "fp": _fingerprint(cmd, vendor, path)}


def discover(extra_dirs=(), flags=None):
    """Every compiler found, one entry per real toolchain. Usable ones first."""
    flags = _mpfr_flags() if flags is None else flags
    cands = _candidates(_dirs(extra_dirs))
    with ThreadPoolExecutor(max_workers=8) as ex:
        idents = [r for r in ex.map(_identify_item, cands) if r]
    groups = {}
    for r in idents:                          # first = earliest on PATH = what `gcc` means to the user
        groups.setdefault((r["vendor"], r["version"], r["triple"], r["fp"]), []).append(r)

    def build(members):
        r = min(members, key=lambda m: len(m["names"]))   # the plainest name; ties keep PATH order
        env = plat.env_with_dir_on_path(_sdk_env(r["vendor"]), os.path.dirname(r["path"]))
        if " " in r["path"]:
            # the Makefiles expand $(GCC) unquoted, so a path with a space would split in two
            pr = {"compiles": False, "links": False, "runs": False, "contracts": None, "contracts_with_fma_flag": None,
                  "reason": "its path contains a space, which the Makefiles cannot pass through $(GCC); "
                            "install it somewhere without one or put it on PATH under a short name"}
        else:
            pr = _probe(r["cmd"], flags, env)
        cid = re.sub(r"[^a-z0-9]+", "-", ("%s-%s" % (r["vendor"], r["version"])).lower()).strip("-")
        return {"id": "%s-%s" % (cid, hashlib.sha1(r["fp"].encode()).hexdigest()[:6]),
                "name": "%s %s" % (r["vendor"], r["version"]), "vendor": r["vendor"], "version": r["version"],
                "triple": r["triple"], "path": r["path"], "command": " ".join(r["cmd"]), "env": env,
                "make_command": " ".join([plat.make_var(r["cmd"][0])] + r["cmd"][1:]),
                "aliases": sorted({m["names"] for m in members}, key=lambda x: (len(x), x)),
                "paths": [m["path"] for m in members], "banner": r["banner"], "flags": flags,
                "usable": pr["runs"], **pr}

    with ThreadPoolExecutor(max_workers=6) as ex:
        out = list(ex.map(build, groups.values()))
    out += msvc_entry()
    out.sort(key=lambda r: (not r["usable"], r["vendor"], r["version"]))
    return out


def msvc_entry():
    """Visual C++ is listed so its absence from the usable set is explained, not mysterious."""
    cl = shutil.which("cl") if plat.is_windows() else None
    if not cl:
        return []
    rc, out = _run([cl], timeout=10)                         # `cl` with no arguments prints its banner
    m = re.search(r"Version\s+(\d+(?:\.\d+)+)", out)
    banner = out.strip().splitlines()[0] if out.strip() else "Microsoft C/C++ Optimizing Compiler"
    return [{"id": "msvc-" + hashlib.sha1(cl.encode()).hexdigest()[:6], "name": "MSVC " + (m.group(1) if m else "?"),
             "vendor": "MSVC", "version": m.group(1) if m else "?", "triple": "x86_64-pc-windows-msvc", "path": cl,
             "command": cl, "make_command": plat.make_var(cl), "env": {}, "aliases": ["cl"], "paths": [cl], "banner": banner,
             "flags": [], "usable": False, "compiles": False, "links": False, "runs": False, "contracts": None,
             "contracts_with_fma_flag": None,
             "reason": "MSVC is not supported: the Makefiles use GCC/Clang options (-O2, -ffp-contract). "
                       "Use MinGW-w64 GCC or clang from MSYS2."}]


def main(argv):
    found = discover()
    if "--json" in argv:
        print(json.dumps(found, indent=2))
        return 0
    print("%-22s %-9s %-26s %-6s %s" % ("COMPILER", "USABLE", "TARGET", "FMA@O2", "PATH (aliases)"))
    for r in found:
        fma = {True: "yes", False: ("with -mfma" if r["contracts_with_fma_flag"] else "no"), None: "?"}[r["contracts"]]
        print("%-22s %-9s %-26s %-6s %s (%s)" % (r["name"], "yes" if r["usable"] else "no", r["triple"], fma,
                                                  r["path"], ", ".join(r["aliases"])))
        if not r["usable"]:
            print("    -> %s" % (r["reason"] or "unknown"))
    print("\n%d compiler(s), %d usable for this project" % (len(found), sum(r["usable"] for r in found)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
