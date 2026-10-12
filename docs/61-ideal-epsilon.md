# The realized ε of ZivSnap

`make certified` runs this. Same oracle as Phase 2 (`docs/21-oracle.md`), pointed
at ZivSnap through the same `snap` entry point, so the comparison cannot favour
the new mechanism by measuring it differently.

## Result

Exact excess of the realized ε over the Laplace value 1/λ, in units of
η = 2⁻⁵³ (λ = 1 unless stated; f(D′) = f(D) + 1):

| B | λ | reference build | **ZivSnap** | Mironov's budget (12·B·η/λ + 2η) |
|---|---|---|---|---|
| 100 | 10 | 13.2 | **1.3** | 122 |
| 20 | 1 | 37.6 | **3.5** | 242 |
| 100 | 1 | 52.0 | **2.7** | 1,202 |
| 400 | 1 | 201.7 | **4.4** | 4,802 |

- ZivSnap's excess is **flat in B** (3.5η → 4.4η over a 20× increase in B).
  Mironov's budget grows linearly in B, and the reference build's excess grows
  with it (37.6η → 201.7η).
- ZivSnap used about 1–2% of the proof's budget where the reference build used
  11–17% at the Phase 2 parameters.
- The exact rational likelihood ratio is **identical across five builds** of
  ZivSnap (contracting, non-contracting, `-ffast-math`, and two with worst-case
  error injected). The same injection changes the uncertified path's ratio.
- All 14 atom boundaries at B=100, λ=10 equal an independent 60-digit
  evaluation of the ideal mechanism.

## What this means, and does not

What ZivSnap removes is the arithmetic slack: the η terms the proof carries for
rounding at each step. What remains, a few η, is the residual of drawing U\* from
a discrete set of doubles rather than a continuum, which has nothing to do with
the compiler.

This is **measured, not proved**. The B-independence is observed at four
parameter points and is a conjecture, of the form ε ≤ 1/λ + c·η with c a small
constant independent of B. Turning that into a theorem for the ideal mechanism is
open and is the obvious next step.

## What ZivSnap does not fix

At B=800, λ=1, ε is **infinite for the ideal mechanism too**: B exceeds
λ·744.44, so the clamp can never bind and the extreme atom shifts with f(D). That
is a defect in the spec's stated parameter range (`dp-fp-check` reports it as
SUPPORT_MISMATCH), not in any implementation, and `test_ideal_epsilon.py`
asserts it so it cannot be claimed otherwise.
