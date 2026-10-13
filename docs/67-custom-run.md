# Custom run: your settings, the same oracle

The **Run on selected** buttons are fixed experiments (for example ε=0.1, B=100, f(D)=1 vs f(D′)=2). The **Custom run** form
in the Run panel lets you pick the inputs instead. It sends them to `tools/custom.py`, which

1. validates them (finite numbers, f(D) and f(D′) must be neighbours: differ by at most the sensitivity),
2. builds the mechanism with the chosen compiler, `-O` level, `-ffp-contract` setting and `-ffast-math` (`make lib`),
3. runs the exact oracle (`tools/oracle`) on the compiled library, and `dp-fp-check` on the parameters and flags,
4. reports the realized ε, Theorem 1's bound, support holes and the checker's findings, while the graph lights the files involved.

Values are in your data's units. Internally they are scaled as diffprivlib does: λ = 1/ε, B = (upper − lower) / (2·sensitivity).

## The three mechanisms

| mechanism | what it is | when it answers |
|---|---|---|
| reference | Mironov's snapping mechanism as written | inside the exact-enumeration limit |
| zivsnap | the certified version (see docs/60) | inside Theorem 1's range (λ < B < 2^46 λ) |
| clamp | ZivSnap with B capped at 300 λ | always (within the atom limit) |

**Why clamp exists.** Past B ≈ 744 λ the noise cannot reach the clamp, so an output reachable under one dataset can be
impossible under its neighbour and ε is infinite (measured: B=800, λ=1 → holes, ε=∞ for reference and ZivSnap). Capping
B at 300 λ keeps 2·B_eff inside the noise reach, so both datasets reach the same atoms. Measured for the same inputs:
0 holes, ε = 1.0000000000000002, within Theorem 1's bound.

**What it costs.** Outputs are clamped to ±B_eff instead of ±B. The UI says so when it happens. It is a different
(smaller-range) mechanism, not a free fix: if you need the wider range, use a mechanism with a different noise design.

## Limits

- The exact oracle's cost grows with the number of output atoms (≈ 2B/Λ + 3). Above 4,000 the run is refused with a
  reason rather than started. `clamp` stays well below it (≤ about 600 atoms).
- Outside Theorem 1's range the certified mechanisms claim nothing, so they are not measured; the reference is, and
  reports what it finds.
- It measures the compiled binary on this machine and compiler; x87 and x86 are not exercised on Apple Silicon.
- Only compilers found by discovery can be chosen; the form uses the first one ticked.
