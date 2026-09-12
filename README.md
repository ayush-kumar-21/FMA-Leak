# FMA-Leak

**Breaking differential privacy guarantees through default compiler
floating-point contraction.**

Compiler Design project. Proposal: `docs/proposal/Review-1_FMA-Leak.docx`.

---

## The claim

GCC, by default and with no unsafe flag requested, fuses the multiply-add at
the heart of the differential-privacy **snapping mechanism** into a single FMA
instruction — replacing two IEEE roundings with one, in exactly the low-order
bits the mechanism's privacy proof reasons about.

The snapping mechanism (Mironov, CCS 2012) is the field's standard defence
against floating-point attacks on differential privacy. It is deployed in
SmartNoise, Google's DP library, and Harvard's PSI.

## Status

Phase 0 complete — premise verified, on this machine, today:

| Finding | Result |
|---|---|
| `fmadd` emitted at plain `-O2`, no unsafe flags | **confirmed** |
| Pre-snap arithmetic perturbed between builds | **15.02% of draws** |
| Snapped outputs differing over 4M samples | **0** |

The third row is the interesting one. The perturbation is real and pervasive,
but the privacy-relevant event has probability ~10⁻¹⁶ per draw — which means
**the experiment the proposal describes returns a false negative**, and so
would every statistical or grey-box DP audit in the literature.

Full argument: `docs/00-day0-findings.md`.

## What the project therefore is

Not "sample two binaries and compare." That was tried on day 0 and it fails.

Instead: build the first **exact, binary-level decision procedure** for a DP
mechanism's output distribution — exploiting monotonicity of the uniform draw
to binary-search exact atom boundaries — and use it to decide, rather than
estimate, whether contraction moves a privacy boundary.

The method is not incidental machinery. It is forced by the problem, and that
is what carries the contribution.

## Layout

```
PLAN.md              44-day phased plan; the todo list and source of truth
docs/00-day0-findings.md   why the method is what it is  <- read first
experiments/00_probe/      reproduces every day-0 number
src/                 the mechanism implementation (Phase 1)
tools/               oracle + progress tracking
results/             committed evidence, one dir per phase
```

## Reproduce

```sh
make -C experiments/00_probe     # all three day-0 findings
./tools/progress.sh              # how far along we are
```

Requires real GCC (not AppleClang): `brew install gcc`.
