# FMA-Leak — Implementation Plan

**Window:** 2026-09-12 → 2026-10-26 (44 days)
**Status:** Phase 0 complete. See `docs/00-day0-findings.md`.

## How to resume after a break

1. Read `docs/00-day0-findings.md` (why the method is what it is).
2. Find the first unchecked `- [ ]` box below — that is the next action.
3. `git log --oneline -15` shows what actually landed.
4. `./tools/progress.sh` prints per-phase completion.

Rules: one commit per checked box, message starts with the box's phase tag
(`P2:`). Never check a box whose evidence isn't committed under `results/`.

---

## The thesis (revised after Phase 0)

The original proposal's experiment — sample both binaries, compare output
distributions — **was run on day 0 and returns a false negative.** The
privacy-relevant divergence has probability ~1e-16 per draw and is unreachable
by sampling.

The project therefore becomes a stronger claim than proposed:

> A compiler optimization enabled by default perturbs 15% of the arithmetic
> inside a deployed DP mechanism, and the resulting privacy violation is
> **provably undetectable by every auditing method in the DP literature**,
> all of which are statistical or source-level. We build the first exact,
> binary-level decision procedure for DP mechanism soundness, and use it to
> settle whether the perturbation crosses a privacy boundary.

Contribution is now two things, not one: a **finding** and a **method that was
necessary to obtain it**. That pairing is what lifts novelty — the method is not
incidental machinery, it is forced by the problem.

---

## Phase 0 — Premise verification ✅ (day 0, complete)

- [x] Locate real GCC (not AppleClang) — GCC 16.2.0 via Homebrew
- [x] Confirm `fmadd` emitted at plain `-O2` in snapping arithmetic
- [x] Confirm `-ffp-contract=off` suppresses it
- [x] Measure pre-snap divergence rate between builds — **15.02%**
- [x] Run the proposal's own experiment at 4M samples — **0 divergences**
- [x] Derive why (~1e-16 per draw) and record the method consequence
- [x] Write `docs/00-day0-findings.md`

**Exit criterion met:** premise true, proposed method proven inadequate,
replacement method identified.

---

## Phase 1 — Faithful mechanism + contraction-sensitivity map (days 1–7)

Goal: an implementation we can defend as faithful to Mironov CCS 2012, and a
precise account of *which* arithmetic sites contraction can and cannot affect.

- [ ] `P1:` Pull exact snapping spec from Mironov CCS 2012 (subagent report → `docs/10-spec.md`)
- [ ] `P1:` Record the exact privacy theorem **including** its machine-epsilon correction terms
- [ ] `P1:` List every arithmetic step the published proof reasons about, one line each
- [ ] `P1:` Implement `src/snapping.c` faithful to spec (clamp, λ, Λ=2^⌈log2 λ⌉, sign, uniform draw)
- [ ] `P1:` Implement the uniform draw exactly as the spec requires (full-precision double, not 53-bit mantissa shortcut, if spec demands)
- [ ] `P1:` Self-check: `demo()` asserting known-answer vectors + support ⊆ multiples of Λ
- [ ] `P1:` **Exactness lattice** — for each multiply-add site, classify the multiply as EXACT (power of 2, ±1, integer-valued) or INEXACT; only inexact sites are contraction-sensitive
- [ ] `P1:` Cross-check the lattice against emitted assembly for GCC/Clang × -O0..-O3
- [ ] `P1:` Quote the real expressions from Google DP (C++) / OpenDP (Rust) / PSI and mark each against the lattice
- [ ] `P1:` Write `docs/11-sensitivity-map.md`

**Exit criterion:** we can state, per site, whether contraction changes the value
and why — and point to the corresponding line in deployed code.

---

## Phase 2 — The exact support oracle (days 8–20) ← novel core

Goal: replace sampling with an exact decision procedure. This is the phase the
project's novelty rests on; budget accordingly.

The key structural fact: for fixed `f(D)` and sign `S`, the map
`U ↦ output` is **monotone and piecewise-constant**. Each output atom's preimage
is therefore a *contiguous run* of the discrete uniform draw space. Boundaries
can be found by binary search — ~53 evaluations each, exact, no sampling error.

- [ ] `P2:` Prove (on paper, `docs/20-monotonicity.md`) that `U ↦ pre-snap` is monotone under BOTH builds, incl. the fused path — a monotonicity break is itself a finding
- [ ] `P2:` Verify monotonicity empirically over a dense grid before relying on it
- [ ] `P2:` Build `tools/oracle` — binary-search the exact boundary draw between adjacent output atoms
- [ ] `P2:` Handle the clamped tails and the sign branch as separate monotone segments
- [ ] `P2:` Emit exact atom probabilities as **rationals over 2^53**, not floats
- [ ] `P2:` Validate oracle against brute force on a reduced parameter set (small λ, small B) where exhaustive enumeration is feasible
- [ ] `P2:` Run oracle against `bin_default` and `bin_off` for the same (f, λ, B, Λ)
- [ ] `P2:` Diff the two supports exactly — identical atom sets? identical boundaries?
- [ ] `P2:` Quantify boundary shift in ulps of the uniform draw space
- [ ] `P2:` Write `docs/21-oracle-results.md`

**Exit criterion:** for a given parameter set we can state — not estimate —
whether the two binaries induce the same output distribution, with the exact
boundary draws as evidence.

**Risk & fallback:** if monotonicity fails under the fused path, the binary
search is invalid. Fallback: segment-wise exhaustive enumeration over the
reduced parameter set, and report the monotonicity break as the finding.

---

## Phase 3 — The privacy consequence (days 21–30)

Goal: turn the distribution difference into a statement about ε.

- [ ] `P3:` For neighbouring datasets D, D′ (sensitivity 1), run the oracle on both
- [ ] `P3:` Compute exact per-atom ratio `p_D(o) / p_D′(o)` for every atom in the support
- [ ] `P3:` Compute `ε_effective = max_o |ln(p_D(o)/p_D′(o))|` exactly, per build
- [ ] `P3:` Compare `ε_effective` against the ε the mechanism *claims* — per build
- [ ] `P3:` **Hole test:** any atom with `p_D(o) > 0` and `p_D′(o) = 0`? This is Mironov's attack condition, now decided rather than sampled
- [ ] `P3:` If a hole exists: construct the concrete distinguisher and measure its advantage
- [ ] `P3:` If no hole: state the exact ε inflation, and whether it exceeds the proof's own machine-epsilon slack (this is the honest-null branch and is still a first)
- [ ] `P3:` Sweep ε ∈ {0.01, 0.1, 1.0}, B ∈ {1, 100, 10⁶} — is there a parameter regime where it bites?
- [ ] `P3:` Write `docs/30-privacy-consequence.md` — the headline result

**Exit criterion:** a decided answer with exact numbers, in either direction.
Both directions are publishable (see proposal §4.5); neither is a failure.

---

## Phase 4 — Compilation matrix + generalization (days 31–38)

Goal: scope the claim honestly. Which real build configurations are affected?

- [ ] `P4:` Matrix: {GCC 16, Clang, AppleClang} × {-O0,-O1,-O2,-O3,-Ofast} × {contract on/off}
- [ ] `P4:` arm64 native FMA (this machine) vs x86-64 via Docker, with and without `-mfma`
- [ ] `P4:` Confirm the documented default split: GCC/AppleClang contract, Clang/MSVC do not
- [ ] `P4:` Extend oracle to discrete Laplace with granularity rounding
- [ ] `P4:` Extend oracle to discrete Gaussian sampling
- [ ] `P4:` Check MPFR-based sampling paths for contraction-sensitive sites
- [ ] `P4:` Audit deployed C/C++ DP code for sites matching the Phase 1 lattice; report counts, not vibes
- [ ] `P4:` Write `docs/40-matrix.md`

**Exit criterion:** a table a reader can use to decide if their build is affected.

---

## Phase 5 — Mitigation, tooling, writeup (days 39–44)

- [ ] `P5:` Evaluate `-ffp-contract=off` scoped to noise-generation TUs only
- [ ] `P5:` Evaluate `#pragma STDC FP_CONTRACT OFF` for function-local control — verify it is actually honoured by GCC (it historically has not been)
- [ ] `P5:` Measure the performance cost of each mitigation
- [ ] `P5:` `tools/contraction-check` — flag inexact multiply-add sites in a marked privacy-critical region, and diff emitted FP ops against source-specified ops
- [ ] `P5:` Reproducibility artifact: one `make reproduce` reruns every headline number
- [ ] `P5:` Final report, `docs/50-report.md`
- [ ] `P5:` Update proposal §3.2 to the exact method, with Phase 0 as the justification
- [ ] `P5:` Rehearse the defence: the 1e-16 argument is the thing to lead with

**Exit criterion:** someone else can rerun the headline number from a clean clone.

---

## Standing risks

| Risk | Trigger | Response |
|---|---|---|
| Monotonicity fails under fusion | Phase 2 check | Report as finding; fall back to exhaustive enumeration on reduced params |
| No hole, negligible ε inflation | Phase 3 | Pivot to the honest-null result — first evidence the compiler can be excluded from the DP TCB. Still a first. Do NOT bury this |
| Prior art overlaps | Subagent audit (pending) | Reframe per audit recommendations before Phase 2 commits |
| Rust/Python scoping objection | Any review | Already scoped in proposal §4.5 — C/C++ under GCC only. Hold that line |
| Oracle too slow at realistic B | Phase 2 | Reduce B, report scaling; exactness matters more than realism here |

## Things deliberately NOT in scope

Formal verification of the compiler. A GCC patch. Rust/Python DP libraries.
Timing side channels. Any mechanism without a floating-point multiply-add.
