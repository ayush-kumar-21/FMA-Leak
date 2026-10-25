#!/usr/bin/env python3
"""Custom run -- the user's own privacy settings, build options and mechanism.

Reads one JSON request on stdin, writes NDJSON events on stdout:

    {"type":"step","nodes":[graph node ids]}   a stage began (drives the live graph)
    {"type":"log","text":...}                  a line for the terminal
    {"type":"result",...}                      the final numbers
    {"type":"error","message":...}             the request was refused or failed

It builds the mechanism with the chosen compiler and flags (`make lib`), then
runs the SAME exact oracle and `dp-fp-check` the fixed experiments use -- no
second measurement path.

Three mechanisms:
  reference  Mironov's snapping mechanism as written.
  zivsnap    the certified version (equals the ideal real-arithmetic mechanism).
  clamp      ZivSnap with the data bound capped at CLAMP_FRACTION noise-reaches.
             Its point is the case the others cannot answer: past the noise reach
             a support mismatch makes epsilon infinite, and past ATOM_LIMIT the
             exact count is too slow to run. Capping B removes both, at an honest
             price -- outputs are clamped to +-B_eff instead of +-B.
"""
import json
import math
import platform
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from oracle import bounds, check, measure, oracle, probe, zivsnap  # noqa: E402

MECHANISMS = ("reference", "zivsnap", "clamp")
OPT_LEVELS = ("-O0", "-O1", "-O2", "-O3", "-Os")
CONTRACT = ("default", "on", "off")
#: Cap on exact enumeration: the oracle's cost is the number of output atoms.
ATOM_LIMIT = 4000
#: B_eff for `clamp`. 2*B_eff must stay within the noise reach (744.44 lambda)
#: so that both datasets reach the boundary atoms; 300 leaves a wide margin.
CLAMP_LAMBDAS = 300.0

NODES = {
    "validate": ["tools/custom.py", "tools/oracle/bounds.py"],
    "build": ["Makefile", "src/snapping.c", "src/snapping.h"],
    "oracle": ["tools/oracle/oracle.py", "tools/oracle/search.py", "tools/oracle/measure.py",
               "tools/oracle/probe.py", "tools/oracle/zivsnap.py"],
    "check": ["tools/dp-fp-check", "tools/oracle/check.py"],
}


def emit(**ev):
    print(json.dumps(ev, default=str), flush=True)


def _num(req, key, default=None, lo=-1e12, hi=1e12):
    v = req.get(key, default)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError("%s must be a finite number" % key)
    return float(v)


def validate(req):
    """Turn a request into checked parameters, or raise ValueError saying why."""
    if not isinstance(req, dict):
        raise ValueError("request must be an object")
    eps = _num(req, "epsilon", lo=1e-6, hi=1e6)
    sens = _num(req, "sensitivity", 1.0, lo=1e-9, hi=1e12)
    lower, upper = _num(req, "lower"), _num(req, "upper")
    f_d, f_dp = _num(req, "f_d"), _num(req, "f_dprime")
    if not lower < upper:
        raise ValueError("lower must be less than upper")
    if abs(f_d - f_dp) > sens * (1 + 1e-12):
        raise ValueError("f(D) and f(D') differ by more than the sensitivity (%g): "
                         "they are not neighbouring datasets" % sens)
    for name, v in (("f(D)", f_d), ("f(D')", f_dp)):
        if not lower <= v <= upper:
            raise ValueError("%s must lie within [lower, upper]" % name)
    mech = req.get("mechanism", "zivsnap")
    opt, contract = req.get("opt", "-O2"), req.get("contract", "default")
    if mech not in MECHANISMS or opt not in OPT_LEVELS or contract not in CONTRACT:
        raise ValueError("unknown mechanism, optimisation level or contraction setting")
    mid = (lower + upper) / 2.0
    return dict(eps=eps, sens=sens, lower=lower, upper=upper, mech=mech, opt=opt,
                contract=contract, fast_math=bool(req.get("fast_math")),
                # scaled to sensitivity 1 and centred, as diffprivlib's _scale_bound does
                lam=1.0 / eps, B=(upper - lower) / (2.0 * sens),
                f_d=(f_d - mid) / sens, f_dp=(f_dp - mid) / sens)


def oracle_cflags(p):
    flags = [p["opt"]]
    if platform.machine().lower() in ("x86_64", "amd64"):
        flags.append("-march=x86-64-v3")
    if p["contract"] != "default":
        flags.append("-ffp-contract=" + p["contract"])
    if p["fast_math"]:
        flags.append("-ffast-math")
    return flags


def effective_B(p):
    """(B actually used, note or None). Only `clamp` ever changes B."""
    cap = CLAMP_LAMBDAS * p["lam"]
    if p["mech"] == "clamp" and p["B"] > cap:
        return cap, ("B=%g exceeds %g lambda; outputs are clamped to +-%g instead, so both "
                     "datasets reach the same atoms and epsilon stays finite" % (p["B"], CLAMP_LAMBDAS, cap))
    return p["B"], None


def atom_estimate(B, lam, Lam):
    return int(2 * B / Lam) + 3


def build_lib(p, make, gcc, outdir, env):
    cmd = [make, "-s", "lib", "OUT=" + str(outdir), "ORACLE_CF=" + " ".join(oracle_cflags(p))]
    if gcc:
        cmd.append("GCC=" + gcc)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=300)
    return r.returncode, (r.stdout + r.stderr).strip()


def run(req, make="make", gcc=None, env=None):
    import os
    env = {**os.environ, **(env or {})}
    emit(type="step", nodes=NODES["validate"])
    try:
        p = validate(req)
    except ValueError as e:
        emit(type="error", message=str(e))
        return 2
    B, note = effective_B(p)
    lam = p["lam"]
    emit(type="log", text="settings: epsilon=%g  lambda=1/epsilon=%g  B=%g  mechanism=%s  flags=%s"
         % (p["eps"], lam, p["B"], p["mech"], " ".join(oracle_cflags(p))))
    if note:
        emit(type="log", text=note)

    # `clamp` runs with B_eff, so the parameter check must see what actually runs
    findings = [] if note else check.check_parameters(p["eps"], p["sens"], p["lower"], p["upper"])
    if note:
        findings += check.check_parameters(p["eps"], 1.0, -B, B)
    findings += check.check_flags(oracle_cflags(p))

    # Theorem 1 side conditions, evaluated on the B actually used
    lam_ok = lam < B and B < lam * 2 ** 46

    out = Path(tempfile.mkdtemp(prefix="fma-custom-"))
    mech = None
    try:
        emit(type="step", nodes=NODES["build"])
        t0 = time.time()
        rc, log = build_lib(p, make, gcc, out, env)
        if log:
            emit(type="log", text=log[-2000:])
        if rc != 0:
            emit(type="error", message="the build failed (exit %d); see the terminal output" % rc)
            return 1
        lib = out / next(f.name for f in out.iterdir() if f.name.startswith("libsnap"))
        emit(type="log", text="built %s in %.1fs" % (lib.name, time.time() - t0))

        mech = (probe.Mechanism if p["mech"] == "reference" else zivsnap.ZivSnap)(lib)
        Lam = mech.lambda_for(lam)
        atoms = atom_estimate(B, lam, Lam)
        result = dict(type="result", mechanism=p["mech"], lam=lam, B=p["B"], B_eff=B,
                      Lambda=Lam, atoms_est=atoms, theorem1_range=lam_ok, clamped=bool(note),
                      flags=oracle_cflags(p),
                      findings=[dict(code=f.code, fatal=f.fatal, detail=f.detail) for f in findings])

        if atoms > ATOM_LIMIT:
            result.update(measured=False, reason=(
                "about %d output atoms; the exact oracle's cost grows with them and the limit is %d. "
                "Reduce B or lambda, or choose the clamp mechanism." % (atoms, ATOM_LIMIT)))
            emit(**result)
            return 0
        if not lam_ok and p["mech"] != "reference":
            result.update(measured=False, reason=(
                "outside Theorem 1's range (lambda < B < 2^46 lambda); the certified mechanisms "
                "do not claim anything there."))
            emit(**result)
            return 0

        emit(type="step", nodes=NODES["oracle"])
        t0 = time.time()
        r = oracle.realized_epsilon(mech, p["f_d"], p["f_dp"], B, lam, Lam)
        infinite = r.ratio == math.inf       # JSON has no Infinity: sent as null + flag
        eps_real = None
        if not infinite:
            lo, hi = measure.ln_bounds(r.ratio)
            eps_real = float((lo + hi) / 2)
        eta = 2.0 ** -53
        bound = float(bounds.theorem1_bound(lam, B, eta)) if lam_ok else None
        emit(type="log", text="oracle: %d atoms (D), %d atoms (D'), %d support hole(s), %.1fs"
             % (len(r.atoms_d), len(r.atoms_dprime), len(r.holes), time.time() - t0))
        result.update(measured=True, epsilon_realized=eps_real, infinite=infinite, epsilon_requested=p["eps"],
                      theorem1_bound=bound, holes=len(r.holes), atoms=len(r.atoms_d),
                      seconds=round(time.time() - t0, 2))
        emit(type="step", nodes=NODES["check"])
        emit(**result)
        return 0
    finally:
        if mech is not None:
            mech.close()           # a loaded DLL cannot be deleted on Windows
        shutil.rmtree(out, ignore_errors=True)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--make", default="make")
    ap.add_argument("--gcc", default=None)
    a = ap.parse_args()
    try:
        req = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        emit(type="error", message="request is not valid JSON")
        return 2
    return run(req, a.make, a.gcc)


if __name__ == "__main__":
    sys.exit(main())
