# 72 -- the dp-bound LLVM pass: results

Design: docs/71. Reproduce: `make llvmcheck`, `make llvm-matrix`, `make llvm-overhead` (clang 23.1.3 from MSYS2,
Windows 11). Raw output: `results/llvm_matrix.md`, `results/llvm_overhead.txt`.

## Verdict tests

Twelve small C files in `tests/llvm/`, each declaring its flags and the verdict it must produce; five tests in
`tests/test_llvm_pass.py` run them. Every unsafe row has a negative control that must stay quiet.

| row | file | flags | verdict | control |
|---|---|---|---|---|
| contraction | `reference_snap_pre.c` | `-O2` | note | `contract_off.c`: clean |
| contraction permitted | `contract_fast.c` | `-O2 -ffp-contract=fast` | note | |
| reassociation | `reassoc_sum.c` | `-O2 -ffast-math` | **error** (vectorised reduction) | `reassoc_off.c`: clean |
| approximate libm | `approx_libm.c` | `-fno-math-errno -fapprox-func` | **error** | `plain_libm.c`: warn only |
| double rounding | `double_rounding.c` | `-O2` | **error** | `single_rounding.c`: clean |
| lost tag | `lost_tag.c` | `-O2` | **error** | |
| unmodelled ops | `unmodelled_ops.c` | `-O2` | **error** | |
| diffprivlib shift/scale | `diffprivlib_shift.c` | `-O2` | **error** | |

Also asserted: the tag leaves no `__dp_bound` symbol at `-O0` or `-O2`; a plain `-O2` build of `src/snapping.c`
has **zero errors** (one contraction note); `-ffast-math` on it is an error; the default build without
`-DDP_CHECK` is assembly-identical to the untagged source.

## The mechanism across the flag matrix

`make llvm-matrix`, tagged `snap_pre` (`cf + sl*ln(U)`) and `snap_sum` (the accumulation):

| | `-O0..-O3`, contract off | contract on | contract fast | `-Ofast` |
|---|---|---|---|---|
| `snap_pre` | clean | note: contraction | note: contraction | **error: reassociation** |
| `snap_sum` | clean | clean | note: contraction (permitted) | **error: reassociation** |

No error on any build without fast-math (12 of 12 cells).

## The C port of diffprivlib's shift/scale path

`src/diffprivlib_shift.c`, each direction tagged `DP_BOUND_OPS(..., 0)` because the proof models no arithmetic
there. The pass errors on both: the forward direction rounds **4** times, the reverse **3**. (docs/40 says
"six floating-point operations"; the source as written has seven. The two directions do `value/sens`,
`- bound`, `lower/sens`, `-` and `+ bound`, `* sens`, `+ lower`.)

## Against the oracle (docs/30)

| row | oracle | the pass | agree? |
|---|---|---|---|
| FMA contraction | safe, eps unchanged | note | **yes** |
| reassociation, `snap_sum` | unsafe, boundaries move | error | **yes** |
| double rounding | structural, numerically undetectable | error | **yes**, as a criterion check -- the pass has no opinion on detectability |
| non-correctly-rounded libm | criterion unsafe, eps **unchanged** | warn | **partly.** IR cannot show a libm is not correctly rounded, so a plain call is a warning; only `afn` is an error |
| reassociation, `snap_pre` | inert (nothing moves) | error under `-Ofast` | **no -- conservative.** `sl = (double)S*lambda` feeds `sl*ln`, a multiply chain the optimizer may regroup. It is harmless only because S = +-1 makes the first multiply exact, which the pass cannot know |
| x87 excess precision | safe (mispredicted by the criterion) | **not observable** | **gap.** x87 is a backend/target choice; clang does not offer `-mfpmath=387` and the 32-bit target was not run |

Every disagreement is a false positive or a blind spot, never a missed error on the rows the oracle measured as
unsafe. The pass is conservative by construction: it reports what the compiler is *allowed* to do, the oracle
what it *did*.

## Limits

* Contraction done in instruction selection (a backend fusing a `contract`-flagged pair) is reported only as
  "permitted", and only where the flag is set.
* At `-O0` locals live in memory, so a tag around a bare local sees only a load; tag the expression itself
  (as `snap_pre` does) to see its operations.
* The tag id is `__LINE__`: two tags on one line collide.
* Only the pass's own arithmetic is checked; an opaque callee such as `ln_cr` is trusted (see docs/21 for that).

## Compile-time cost

`src/snapping.c` at `-O2`, 25 interleaved runs, median of the whole clang process: **66.6 ms without, 67.5 ms
with** the pass (+0.9 ms, +1.3%). One file, one machine; the figure includes loading the plugin.
