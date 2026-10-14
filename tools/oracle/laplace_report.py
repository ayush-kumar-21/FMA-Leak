#!/usr/bin/env python3
"""Support mismatch of diffprivlib's Laplace, per variant (docs/73-second-mechanism.md). Writes results/laplace.md.

For each variant: draw N outputs at input 0, then count the ones the NEIGHBOURING input 1 cannot produce at all
(`laplace.unreachable_mass`; a superset test, so every count is a lower bound proven without trusting the sampler).
Such an output identifies the input with certainty: realized epsilon is infinite on that share of the mass.

The real diffprivlib is used when it can be imported (pip install diffprivlib); the C variants need `make laplace`."""
import os
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import laplace as L  # noqa: E402

N = int(os.environ.get("LAP_N", "20000"))
SEED = 20261016
V0, V1 = 0.0, 1.0


def real_library():
    """diffprivlib's own Laplace and the uniforms it consumed, or None. Its package import pulls scikit-learn,
    whose newer releases break diffprivlib's models; the mechanism does not need them, so models is stubbed."""
    try:
        import numpy as np
        sys.modules.setdefault("diffprivlib.models", types.ModuleType("diffprivlib.models"))
        import diffprivlib
        from diffprivlib.mechanisms import Laplace
        return np, diffprivlib, Laplace
    except Exception:
        return None


def fused_final_op(lib, scale):
    """Did this build fuse `value - scale*noise`? Compare with the two roundings done separately."""
    for u in L.draws(400, 5):
        n = lib.lap_noise(*u)
        if lib.lap_output(V1, scale, *u) != V1 - scale * n:
            return True
    return False


def fused_noise(on, off):
    """Did contraction change the noise sum `a*b + c*d`? Compare the build with the contraction-off build."""
    return any(on.lap_noise(*u) != off.lap_noise(*u) for u in L.draws(400, 5))


def main():
    rows = []
    us_py = L.draws(N, SEED)
    real = real_library()
    for eps in (1.0, 0.1):
        scale = 1.0 / eps
        if real:
            np, dpl, Laplace = real
            uni = np.random.RandomState(SEED).random_sample(4 * N).reshape(N, 4)
            mech = Laplace(epsilon=eps, sensitivity=1.0, random_state=SEED)
            outs = [mech.randomise(V0) for _ in range(N)]
            k, n, ci = L.unreachable_mass(outs, V1, scale, False)
            same = sum(1 for o, u in zip(outs, uni) if o == L.output_py(V0, scale, tuple(float(x) for x in u)))
            rows.append((eps, f"diffprivlib {dpl.__version__} (numpy {np.__version__})", "separate ufuncs", k, n, ci,
                         f"port matches it on {same}/{n} draws"))
        else:
            rows.append((eps, "diffprivlib", "not installed: skipped", 0, 0, (0, 0), ""))
        outs = [L.output_py(V0, scale, u) for u in us_py]
        k, n, ci = L.unreachable_mass(outs, V1, scale, False)
        rows.append((eps, "python libm port", "separate operations", k, n, ci, ""))
        for name, label in (("libm_off", "C, libm log/cos, contraction off"), ("libm_on", "C, libm log/cos, contraction on"),
                            ("cr_off", "C, correctly rounded log/cos, contraction off"),
                            ("cr_on", "C, correctly rounded log/cos, contraction on")):
            lib = L.load(name)
            if lib is None:
                rows.append((eps, label, "run `make laplace`", 0, 0, (0, 0), ""))
                continue
            fused = fused_final_op(lib, scale)
            nz = name.endswith("_on") and fused_noise(lib, L.load(name[:-3] + "_off"))
            outs = [lib.lap_output(V0, scale, *u) for u in us_py]
            k, n, ci = L.unreachable_mass(outs, V1, scale, fused)
            arith = f"noise sum {'fused' if nz else 'not fused'}, final op {'fused' if fused else 'not fused'}"
            rows.append((eps, label, arith, k, n, ci,
                         "a fused final op widens the neighbour's support, so this bound is weaker" if fused else ""))
    md = ["# diffprivlib Laplace: outputs at input 0 that input 1 cannot produce", "",
          f"{N} draws per row, seed {SEED}. Shares are lower bounds (a superset test of the neighbour's support); "
          "95% Wilson intervals.", "",
          "| epsilon | variant | arithmetic | impossible at the neighbour | 95% interval | note |", "|---|---|---|---|---|---|"]
    for eps, label, arith, k, n, ci, note in rows:
        share = f"{k}/{n} = {100 * k / n:.1f}%" if n else "-"
        iv = f"{100 * ci[0]:.1f}% to {100 * ci[1]:.1f}%" if n else "-"
        md.append(f"| {eps} | {label} | {arith} | {share} | {iv} | {note} |")
    runs = L.preimage_runs()
    md += ["", "## The snapping oracle's precondition", "",
           "Draws ordered by u1, output buckets of width 2^-8: a bucket's preimage is "
           f"{runs['median_runs']} separate runs at the median (max {runs['max_runs']}); only "
           f"{runs['single_run_buckets']} of {runs['buckets']} buckets are one contiguous run. For snapping it is always 1.", ""]
    # Without the real library the table has no diffprivlib rows: keep it apart, never overwrite the real one.
    name = "laplace.md" if real else "laplace-no-diffprivlib.md"
    out = Path(__file__).resolve().parent.parent.parent / "results" / name
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(md), encoding="utf-8")
    print("\n".join(md))


if __name__ == "__main__":
    main()
