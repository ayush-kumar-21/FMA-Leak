# FMA-Leak

**Breaking differential privacy guarantees through default compiler
floating-point contraction.**

Compiler Design project. Proposal: `docs/proposal/Review-1_FMA-Leak.docx`.

---

## Scope: what this project is

The research question is how a **compiler floating-point transformation affects a differential-privacy guarantee**.
Everything on the main line serves it: the experiments (`make probe`, `make signed`), the exact realized-ε oracle
(`make oracle`), the signed-error criterion and its checker (`make check`), the audits of deployed libraries, **ZivSnap**
(a snapping mechanism whose output does not depend on the compiler, `make certified`, `make bench`), and compiler
discovery to run all of it on every compiler on a machine. The graph UI only *shows* those results.

A general-purpose editor (project explorer, a make-rules editor, a graph of any project) was built and then deliberately
**kept off the main line** because it is not about the research. It is preserved, unmodified, on the branch
`extras/editor` (`git checkout extras/editor`), and can be brought back with `git revert` of the four revert commits.

Demo outline that stays on the claim: `docs/66-demo.md`.

---

## The claim

**Differential privacy needs a *signed* error criterion, and every existing
floating-point analysis tool is unsigned.**

> A floating-point transformation preserves an ε-DP proof of Mironov's form
> **iff it does not increase the per-operation rounding error of any step the
> proof bounds.**

Accuracy tooling (BMOA, FLiT, Verificarlo, VERROU) measures `|error|`. For
privacy the sign decides everything: error-*decreasing* transformations are
safe, error-*increasing* ones are not. Privacy researchers never ask what the
toolchain delivers; numerics researchers never sign the error.

## Live project graph (the UI)

```sh
make graph      # http://localhost:8777 in your browser
make app        # the same UI in its own window (needs `uv`; falls back to the browser if no native web view)
```

Every file, make target and phase is a node, with what it is. The buttons run the real targets and stream
their output. You get: a step-by-step execution trace over the graph; a **Detailed results** tab with bar
charts and a table of every value and what it means; **compiler discovery** (every C compiler on the machine,
run the same target on several and compare); a light/dark theme; a terminal you can drag taller.

**Execution monitor** (`/monitor` on the same server, or `make monitor T=reproduce` in a terminal) shows what a run
actually executes, step by step: every recipe line and `$(shell)` call with its make target, make level, process
and timing; for each compiler invocation the pipeline stages it runs, every flag with the compiler-design concept
behind it (contraction, target ISA, optimisation level, excess precision, symbol resolution ...), the macros and
`#if` branches it compiles, the predicted fate of `a*b+c` with the project's verdict, and on demand the function as
source, LLVM IR / GIMPLE and assembly plus the linked symbol table; the Makefile variables; per-test results; an
exact walk of one draw through the mechanism's spec steps, fused and unfused; and, after the run, which libraries
really computed one rounding or two. Runs are recorded in `.monitor/runs/` (`python tools/monitor.py show`).

An optional **Explain with AI** tab answers questions about the project with a local model through Ollama, from
the project's own documents, with citations and mechanical checks. It is off until you ask, it installs nothing
without a confirmation showing the exact command, and its accuracy has been measured and is limited:
`docs/63-local-ai.md`, `docs/64-rag.md`.

**Windows.** Build and run from an MSYS2 UCRT64 shell (`pacman -S make mingw-w64-ucrt-x86_64-gcc
mingw-w64-ucrt-x86_64-mpfr mingw-w64-ucrt-x86_64-python`), then `make graph` or `make app`. MinGW-w64 GCC and clang
are discovered; MSVC is listed but unsupported (the Makefiles use GCC/Clang options). The step-by-step trace needs
MSYS `make`; with another `make` the run still works, without the trace. Compilers installed under a path with a
space are listed as unusable, because the Makefiles do not quote `$(GCC)`. Local-AI install uses `winget`.
*Honest status: this support was written and unit-tested by simulation on macOS. It has not been run on a Windows
machine by the author; the `reproduce-windows` CI job is the first real test and is informational until it passes.*

## Status

Phase 0 complete — premise verified, on this machine, today:

| Finding | Result |
|---|---|
| `fmadd` emitted at plain `-O2`, no unsafe flags | **confirmed** |
| Pre-snap arithmetic perturbed between builds | **14.99% of draws** |
| Snapped outputs differing over 4M samples | **0** (from 473,223 perturbed inputs) |
| Fused result worse than unfused (200k draws) | **0 — never** |
| Contraction sensitivity depends on source spelling | **confirmed** (F5) |
| Exact realized ε from a compiled binary | **0.10000000000000146** |
| Contraction changes realized ε | **no** — 0 of 16 atom boundaries move |
| Mechanism is ε-DP everywhere Theorem 1 permits | **no** — support mismatch at λ=1, B=800 |

The proposal's headline hypothesis — *"a compiler optimization breaks the
snapping mechanism's proof"* — **is false, and we refuted it on day 0.** FMA
removes a rounding, landing strictly inside the error envelope Mironov's Lemma 1
allows. A proof bounded by `error ≤ X` is not broken by delivering `error < X`.

Two further corrections: no C/C++ snapping implementation exists (Google's
library does not implement snapping), and the differential-compilation method
was published six weeks ago as BMOA (arXiv:2607.27270).

Full record: `docs/12-refutation-and-pivot.md`.

## What the project therefore is

The refutation contains the contribution. FMA-safety is not a failed hypothesis —
it is the worked example that *establishes* the signed-error criterion, proved
rather than hoped for. The criterion then predicts what **is** unsafe: double
rounding, x87 excess precision, reassociation, non-correctly-rounded libm.

**Refined by Phase 3:** the criterion identifies where a *proof's assumptions*
break, which is not the same as where a *mechanism leaks*. Both a
non-correctly-rounded libm and smartnoise's double rounding violate the
assumptions and leave realized ε untouched — the snap absorbs them. See
`docs/30-criterion-validation.md`.

On its first outing it flags two unreported defects in shipping DP libraries:

- **smartnoise-core** reports ε computed with η = 2⁻¹¹⁸ while the executed
  addition delivers η = 2⁻⁵³, and double-rounds MPFR→f64;
- **diffprivlib** silently falls back from `crlibm.log_rn` to `np.log`, which is
  not correctly rounded — violating the proof's sole libm assumption.

Method: an exact post-compilation **oracle** computing a mechanism's *realized*
ε from the arithmetic that actually executes — monotone boundary search over
exact rationals, no sampling. Day 0 proved sampling cannot work here: the
privacy-relevant event has probability ~10⁻¹⁶ per draw, unreachable by every
statistical or grey-box DP audit in the literature.

## Layout

```
PLAN.md              44-day phased plan; the todo list and source of truth
docs/00-day0-findings.md   why sampling cannot work  <- read first
docs/10-spec.md            Mironov's exact spec + the 9 rounding assumptions
docs/11-ledger.md          rounding-assumption ledger, one row per arithmetic site
docs/12-refutation-and-pivot.md   what was refuted and what replaced it
docs/20-monotonicity.md    bisection's precondition, argued and measured
docs/21-oracle.md          what the oracle measures
docs/30-criterion-validation.md  criterion vs oracle  <- the headline result
docs/40-deployed-audit.md  the oracle applied to shipping code
docs/41-disclosure-draft.md  UNSENT drafts for the two affected libraries
docs/50-report.md          final report  <- start here for the whole story
docs/51-proposal-revision.md  corrected §3.2/§4 and related-work positioning
tools/dp-fp-check          the checker
docs/20-oracle-design.md   design for the exact realized-ε oracle  <- the novel core
experiments/00_probe/      reproduces every day-0 number
src/                 the mechanism implementation (Phase 1)
tools/               oracle + progress tracking
results/             committed evidence, one dir per phase
```

## Reproduce

```sh
# On x86-64, FMA needs an explicit -march: the baseline ISA has no FMA unit and
# nothing contracts. On arm64 (Apple Silicon) FMA is baseline; drop ARCH.
make -C experiments/00_probe ARCH=-march=x86-64-v3   # F1,F2,F3,F5
python3 experiments/00_probe/signed_error.py         # FMA-never-worse refutation
./tools/progress.sh                                  # how far along we are
```

`make` asserts, it does not merely print: F3 fails if contraction turns out to be
inert (day 0's original F3 was, and reported a meaningless zero), and F5 fails if
the three source spellings stop disagreeing. On a target with no FMA unit both
guards report "not applicable" and pass, rather than failing spuriously.

Requires a compiler that contracts. GCC and Clang
both work, and every number in `docs/` reproduces bit-identically under either —
pass `GCC=clang` to any target. Note the two differ on *when* they contract:
GCC from `-O2`, Clang from `-O0`. on macOS use real GCC rather than AppleClang
(`brew install gcc`, then `make GCC=/opt/homebrew/opt/gcc/bin/gcc-16`).
