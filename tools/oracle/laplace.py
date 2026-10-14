"""The oracle's second mechanism: diffprivlib's Laplace (docs/73-second-mechanism.md).

The snapping oracle (docs/20) is exact because one monotone draw U* has contiguous preimages, so an atom's
mass is the single subtraction b - a. This mechanism takes FOUR uniforms and its output is
    value - scale * ( ln(1-u1) cos(pi u2) + ln(1-u3) cos(pi u4) )
so a bucket's preimage is a region of a 4-dimensional grid and no such interval structure exists
(`preimage_runs` measures that). What the arithmetic does support is a one-sided, assumption-free test:

    can an output o be produced at the NEIGHBOURING input at all?

`reachable(v, scale, o, fused)` answers it with a superset of the neighbour's support (every double, or every
real the fused product can take), so "no" is a proof the neighbour cannot produce o, whatever the sampler is.
An output that the other input cannot produce identifies the input with certainty: realized epsilon is
infinite there, and `unreachable_mass` measures how much probability sits on such outputs."""
import ctypes
import math
import os
import platform
import random
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
GRID = 2.0 ** -53  # numpy's random() and random.random() both return multiples of 2^-53 in [0, 1)

# the line this port is checked against (diffprivlib/mechanisms/laplace.py, Laplace._laplace_sampler)
SOURCE_LINE = "np.log(1 - unif1) * np.cos(np.pi * unif2) + np.log(1 - unif3) * np.cos(np.pi * unif4)"


def draws(n, seed):
    r = random.Random(seed)
    return [tuple(r.getrandbits(53) * GRID for _ in range(4)) for _ in range(n)]


def noise_py(u1, u2, u3, u4):
    """The sampler with the platform libm, one operation at a time (as numpy runs it)."""
    return math.log(1 - u1) * math.cos(math.pi * u2) + math.log(1 - u3) * math.cos(math.pi * u4)


def output_py(v, scale, u):
    return v - scale * noise_py(*u)


def _dll_dirs():
    if platform.system() == "Windows" and hasattr(os, "add_dll_directory"):
        import shutil
        cc = shutil.which("gcc") or shutil.which("clang")
        for d in (os.environ.get("MINGW_BIN"), cc and os.path.dirname(cc), r"C:\msys64\mingw64\bin"):
            if d and os.path.isdir(d):
                try:
                    os.add_dll_directory(d)
                except OSError:
                    pass


def load(name):
    """A compiled variant of src/laplace.c, built by `make laplace`."""
    suffix = {"Windows": ".dll", "Darwin": ".dylib"}.get(platform.system(), ".so")
    path = ROOT / ".build" / f"liblap_{name}{suffix}"
    if not path.exists():
        return None
    _dll_dirs()
    lib = ctypes.CDLL(str(path))
    d = ctypes.c_double
    lib.lap_output.restype = d
    lib.lap_output.argtypes = [d] * 6
    lib.lap_noise.restype = d
    lib.lap_noise.argtypes = [d] * 4
    return lib


# ---- reachability -------------------------------------------------------------------------------------

def _half_gaps(o):
    up = (Fraction(math.nextafter(o, math.inf)) - Fraction(o)) / 2
    down = (Fraction(o) - Fraction(math.nextafter(o, -math.inf))) / 2
    return up, down


def reachable(v, scale, o, fused):
    """Is there ANY double y with  fl(v - fl(scale*y)) == o  (unfused)  or  fl(v - scale*y) == o  (fused)?
    Superset test: a False is a proof; a True only means this test cannot rule o out."""
    V, S, O = Fraction(v), Fraction(scale), Fraction(o)
    if not fused:  # the product is rounded first; its result x ranges over every double
        x0 = float(V - O)
        for x in (x0, math.nextafter(x0, math.inf), math.nextafter(x0, -math.inf)):
            if float(V - Fraction(x)) == o:
                return True
        return False
    up, down = _half_gaps(o)  # fused: the product is exact, so the real v - scale*y must land within a half-gap of o
    lo, hi = (V - (O + up)) / S, (V - (O - down)) / S
    y = float(lo)
    if Fraction(y) < lo:
        y = math.nextafter(y, math.inf)
    return Fraction(y) <= hi


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    w = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - w) / d, (c + w) / d)


def unreachable_mass(outputs, v_other, scale, fused):
    """Fraction of `outputs` (drawn at one input) that the neighbouring input v_other cannot produce at all."""
    k = sum(1 for o in outputs if not reachable(v_other, scale, o, fused))
    return k, len(outputs), wilson(k, len(outputs))


# ---- the precondition the snapping oracle needs, checked ----------------------------------------------

def preimage_runs(n=60000, seed=1, width=2.0 ** -8, span=4.0):
    """Order the draws by u1 (the closest analogue of the single draw U*) and count, for every output bucket,
    how many separate runs it occupies. Snapping: always 1 (contiguous preimage). Here: many."""
    us = sorted(draws(n, seed))
    runs, last = {}, {}
    for i, u in enumerate(us):
        o = noise_py(*u)
        if abs(o) >= span:
            continue
        b = math.floor(o / width)
        if last.get(b) != i - 1:
            runs[b] = runs.get(b, 0) + 1
        last[b] = i
    vals = sorted(runs.values())
    return {"buckets": len(vals), "median_runs": vals[len(vals) // 2], "max_runs": vals[-1],
            "single_run_buckets": sum(1 for r in vals if r == 1)}
