# 71 -- the dp-bound LLVM pass: design

(Referenced by PLAN.md Phase 6 as already written; it was not in the repository, so this is the design as built.)

## What it checks

The criterion (docs/12): *a floating-point transformation preserves a Mironov-form eps-DP proof iff it does
not increase the per-operation rounding error of any step the proof bounds.* Everything before this phase
checked it by measuring (the oracle) or by reading assembly (`dp-fp-check`). The pass checks it **inside the
compiler**, on the IR the optimizer actually produced, and gives a signed verdict instead of a count.

## Tagging

`src/dp_bound.h` defines two macros. `DP_BOUND(e)` marks an expression the proof bounds; `DP_BOUND_OPS(e, n)`
also states that the proof models at most `n` roundings in `e`. Without `-DDP_CHECK` both expand to `(e)`:
the default build is byte-identical (a test compares the assembly). With `-DDP_CHECK` they expand to a call
`__dp_bound(e, __LINE__)`, declared `const, nothrow`, which the pass reads and then **deletes**, so no extra
symbol is needed at link time and the backend sees the real arithmetic.

## Two snapshots, one comparison

| | where | sees |
|---|---|---|
| early | `registerPipelineStartEPCallback` | the arithmetic as the source wrote it (clang has already turned `a*b+c` into `llvm.fmuladd` under the default `-ffp-contract=on`) |
| late | `registerOptimizerLastEPCallback` | what the optimizer is about to hand to the backend |

For each tag the pass walks the value graph backwards from the tagged argument, stopping at loads, arguments
and opaque calls, and records: counts of `fadd fsub fmul fdiv fptrunc fma fmuladd`, vector FP ops and
`vector.reduce.*`, libm calls, fast-math flags (`reassoc afn contract`), and whether an `fptrunc` rounds a
result computed in a wider type. Tags are matched across snapshots by their id.

## Verdicts

| verdict | trigger |
|---|---|
| note `contraction` | a fused op appears that was not in the source, or `contract` is permitted. Removes a rounding: safe |
| warn `libm` | a libm call. The proof needs a correctly rounded log; libm does not promise one |
| error `reassociation` | a vectorised reduction, vectorised FP arithmetic, or a `reassoc`-flagged op that feeds an op of the same kind (something to regroup). A `reassoc` flag with nothing to regroup is a note (inert) |
| error `approx-libm` | an `afn`-flagged libm call or intrinsic |
| error `double-rounding` | an `fptrunc` of a result computed in a wider type |
| error `lost-tag` | the tag was in the early snapshot and gone from the late one |
| error `unmodelled` | `DP_BOUND_OPS(e, n)`: the source rounds more than `n` times |

Errors go through `LLVMContext::emitError`, so the compile fails; warnings and notes print to stderr in a fixed
shape (`dp-bound <kind> [tag N in fn]: <reason>`) that the tests match.

## Choices and what they cost

* **Counting rounding is not the rule.** Unrolling duplicates ops, so a before/after count would flag loops
  that are fine. Verdicts come from flags, vector shape and the `fma`/`fptrunc` patterns instead.
* **An opaque call is a leaf.** `ln_cr` (MPFR) is not looked into; whether it is correctly rounded is the
  oracle's job (`LN_MODE` variants), not the pass's.
* **The tag blocks middle-end fusion across its boundary** (it is a call). That is deliberate -- the tagged
  expression is the unit the proof bounds -- and means a build with the pass is not guaranteed identical to a
  build without it. The default build, without `-DDP_CHECK`, is.
* **Backend-only transformations are invisible.** Contraction that happens in instruction selection, and x87
  excess precision, are not IR. See docs/72.
