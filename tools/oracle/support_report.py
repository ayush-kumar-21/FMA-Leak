#!/usr/bin/env python3
"""The corrected ceiling on B (docs/74-support-theorem.md). Writes results/support.md."""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from oracle import support as S  # noqa: E402


def main():
    rows = ["# The support condition: the largest B that keeps every neighbouring pair's support equal", "",
            "| lambda | Lambda | largest safe B | as a multiple of lambda | Theorem 1's stated ceiling 2^46 lambda | stated / true |",
            "|---|---|---|---|---|---|"]
    for lam in (0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0, 10.0, 12.5, 16.0, 100.0):
        Lam = S.lattice(lam)
        Bm = S.max_safe_B(lam, Lam)
        stated = math.ldexp(lam, 46)
        rows.append(f"| {lam:g} | {Lam:g} | {Bm:.6g} | {Bm / lam:.2f} | {stated:.4g} | {stated / Bm:.3g} |")
    rows += ["", "Safe means: no pair f(D), f(D') in [-B, B] with |f(D) - f(D')| <= sensitivity has different supports.",
             "One ulp above the value in the table, such a pair exists and realized epsilon is infinite.", ""]
    out = Path(__file__).resolve().parent.parent.parent / "results" / "support.md"
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(rows), encoding="utf-8")
    print("\n".join(rows))


if __name__ == "__main__":
    main()
