# 73 -- the second mechanism: diffprivlib's Laplace

Question (PLAN 6b): does the oracle generalise beyond snapping? Answer: **its exact method does not, its
central test does** -- and applied to diffprivlib's `Laplace` the test finds that a third of the probability
mass at one input is impossible at its neighbour.

Reproduce: `make laplace` (C variants, tests); for the real library, run
`python tools/oracle/laplace_report.py` with an interpreter that has `diffprivlib` (`pip install diffprivlib`).
Raw table: `results/laplace.md`. Code: `src/laplace.c`, `tools/oracle/laplace.py`, `tests/test_laplace.py`.

## The mechanism

`diffprivlib/mechanisms/laplace.py`, class `Laplace` (version 0.6.6), the sampler from Holohan & Braghin,
"Secure Random Sampling in Differential Privacy" (arXiv:2107.10138):

```python
def _laplace_sampler(unif1, unif2, unif3, unif4):
    return np.log(1 - unif1) * np.cos(np.pi * unif2) + np.log(1 - unif3) * np.cos(np.pi * unif4)
...
scale = self.sensitivity / (self.epsilon - np.log(1 - self.delta))
return value - scale * standard_laplace
```

The task list called this "inverse-CDF sampling"; it is not. It sums two products of a log and a cosine of four
uniforms. The class docstring says the four-uniform design is "to prevent against reconstruction attacks due to
limited floating point precision". The library also ships a separate `Snapping` mechanism whose docstring says it
"eliminates a weakness to floating point errors in the classic Laplace mechanism with standard Laplace sampling".

## Ledger rows (as in docs/11)

There is no Mironov-style proof here; the baseline is the real-number mechanism. "Verdict" is whether the site
can *add* error beyond the half-ulp every IEEE operation already carries.

| # | Site | Ideal | Source delivers | Delivered by | Verdict |
|---|---|---|---|---|---|
| 1 | `u1..u4` | continuous uniform | `random()`: multiples of 2^-53 in [0,1) | numpy `RandomState` | discretised, by design |
| 2 | `1 - u` | exact | exact: a multiple of 2^-53 in (0,1] is representable | `subtract` ufunc | **exact** |
| 3 | `log(1-u)` | exact | not correctly rounded, up to about 1 ulp | numpy `log` | unsigned error |
| 4 | `pi * u2` | exact | `np.pi` is itself rounded; one more rounding. `cos(np.pi/2)` is 6.1e-17, not 0 | `multiply` | unsigned error |
| 5 | `cos(.)` | exact | not correctly rounded | numpy `cos` | unsigned error |
| 6 | `log * cos` (x2) | exact | one rounding each | `multiply` | one rounding |
| 7 | `t1 + t2` | exact | one rounding; **a compiler may fuse it with the second product** (C port) | `add` ufunc | contractible: **safe by the criterion** |
| 8 | `scale = sens/(eps - log(1-delta))` | exact | `delta = 0`: `log(1) = 0` exactly, one division | `divide` | one rounding |
| 9 | `scale * noise` | exact | one rounding; contractible with 10 | `multiply` | contractible |
| 10 | `value - scaled` | exact | one rounding **of the output itself** | `subtract` | the defect lives here |

numpy runs each operation as its own ufunc, so the library itself can never contract 7, 9 or 10. A compiled port can,
which is why `src/laplace.c` exists.

## Does the oracle's precondition hold? No.

The snapping oracle is exact because one monotone draw `U*` gives every output bucket a contiguous preimage, so
atom mass telescopes to `b - a`. Here the output depends on four uniforms. Ordering draws by `u1`, output buckets
of width 2^-8 occupy a median of **16 separate runs** (maximum 140); only **56 of 2023** buckets are a single
contiguous run (snapping: always 1). The preimage of an output is a region of a 4-dimensional grid of 2^212
points. The bisection, the boundary enumeration and the exact `Pr[U* in [a,b)] = b - a` all fail, and exact
realized epsilon cannot be computed this way.

## What does carry over: the neighbour-support test

Realized epsilon is infinite as soon as one output is possible at input `v` and impossible at its neighbour `v'`.
For the last operation `o = fl(v - x)`, the set of outputs `v'` can reach is contained in
`{ fl(v' - x) : x any double }`, whatever the sampler is. `reachable(v', scale, o, fused)` decides membership in that
superset exactly (rational arithmetic), so a "no" is a **proof** that `v'` cannot produce `o`. With a fused final
operation the product is exact, and the test uses the wider superset `{ fl(v' - scale*y) : y a double }`.

The reason it bites: `1 - x` for `x` in [0.5, 1) is a multiple of 2^-53, so near zero input 1 can only produce
multiples of 2^-53, while input 0 produces `-scale*noise` with whatever low bits the noise has.

## Results (`results/laplace.md`; 20,000 draws at input 0, neighbour input 1)

Share of outputs at input 0 that input 1 cannot produce at all (lower bound, 95% Wilson interval):

| epsilon | diffprivlib 0.6.6 | C libm, contraction off | C libm, contraction on | C correctly rounded, off | C correctly rounded, on |
|---|---|---|---|---|---|
| 1.0 | **35.1%** (34.5-35.8) | 34.8% | **42.8%** | 34.8% | 42.8% |
| 0.1 | **7.2%** (6.8-7.5) | 7.3% | 4.9% (weaker bound*) | 7.3% | 4.9%* |

* with a fused final operation the neighbour's support is wider, so the test proves less, not necessarily that the
mass fell.

* **The library itself has it.** The real `Laplace` gives 35.1% at epsilon 1 and 7.2% at epsilon 0.1. The port
  reproduces the library bit for bit on all 20,000 draws (same seed, same uniforms).
* **Realized epsilon is infinite on that mass**: an output below about 0.5 in magnitude whose bits are finer than
  2^-53 says "the input was 0, not 1" with certainty and zero false positives.
* **Correctly rounded log and cos change nothing** (34.8% either way): the defect is not in the log or the cosine.
* **Contraction changes the size, not the verdict.** Fusing `a*b + c*d` skips a rounding, gives the noise finer
  bits, and raises the share from 34.8% to 42.8%. This is the criterion's blind spot made concrete: contraction is
  error-decreasing at every site, so "safe", yet a mechanism whose output rounding is the defect gets *worse*
  when the noise gets more precise. There is no proof here for contraction to preserve.
* Negative controls (in `tests/test_laplace.py`): every output of an input is reachable from that same input (0
  impossible of 2000); `reachable` never rejects an output the arithmetic produced (6000 random cases, fused and
  unfused); and the 4-uniform sampler is bit-identical to the library's.

## Severity and framing

* The share is large and the test needs no rare event: unlike snapping's 10^-323 atom, a third of the draws at
  epsilon 1 identify the input. It needs the raw floating-point output and a neighbouring pair whose outputs have
  different grid coarseness (here 0 and 1; any pair of different magnitude works).
* **This is Mironov's 2012 attack, not a new one**, and the library knows the classic Laplace has a weakness: it
  ships `Snapping`. What is measured here is narrower: the class that claims, via four-uniform sampling, to guard
  against floating-point precision attacks still has the output-side support mismatch. I read the sampler paper's
  claim only as the docstring states it; its threat model (reconstruction of the sampled noise) may differ from
  the distinguishing attack tested here, so this is a measurement against the docstring, not a refutation of the
  paper.
* Mitigations the repo already documents: snapping (docs/10) or integer noise on a power-of-two grid (docs/40,
  Google's approach).

## Not done

* Exact epsilon for this mechanism (impossible by the method above); the 35.1% is a lower bound.
* x87 / reassociation / vectorisation of the C port.
* Other inputs and sensitivities beyond the pair (0, 1) at epsilon 1 and 0.1.
* No disclosure drafted; the library's own `Snapping` docstring suggests the classic weakness is known.
