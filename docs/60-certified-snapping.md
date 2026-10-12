# ZivSnap: a compiler-invariant snapping mechanism

## The problem it addresses

Phases 0-3 showed that no single compiler transformation breaks the snapping
mechanism's proof: contraction is safe, and the transformations that violate the
proof's assumptions (double rounding, reassociation, a non-correctly-rounded
libm) are absorbed by the final snap. What remains is a weaker, practical
problem: **the mechanism's output still depends on the build.** Two correct
compilers can return different outputs for the same `(f, U*)`, because the
pre-snap value lands on different sides of a rounding boundary. The proof copes
with that by carrying eta slack terms; it does not remove the dependence.

## The algorithm

The ideal mechanism is `clamp(round(clamp(f) + S*lambda*ln U*))` evaluated in
exact real arithmetic. ZivSnap returns that value for every input:

1. Split `cf = Lambda*c_int + c_frac` exactly (`c_frac < Lambda`), then compute
   `w = c_frac + sl*ln(U)` in double, with an absolute bound
   `err = 2^-47 * (c_frac + |sl*ln U|)` on how far *any* build in the envelope can
   be from the real value. Only `w` is floating point; `c_int` is an exact integer.
2. If `y` is farther than `err` from a rounding tie, the output is certified.
3. Otherwise decide it exactly: MPFR interval arithmetic with directed rounding
   brackets the true value, `floor(y/Lambda + 1/2)` is monotone, so when both ends
   agree that integer is the answer. Precision doubles until they do.

`y` is irrational for `U* in (0,1)`, so it never lies exactly on a boundary and
step 3 terminates. Step 3 is reached with probability about `2^-46` per call.

## The envelope (what is assumed)

libm `log` within 8 ulp; every `+` and `*` within 1 ulp. That covers contraction,
x87 excess precision and double rounding (each stays under 1 ulp), and a libm
looser than correct rounding. It does **not** cover a libm worse than 8 ulp, and
it assumes `snap_check_params` holds. Both are stated limits, not proofs about
every machine.

## Evidence (`make certified`)

- Equals an independent 60-digit `decimal` reference on 20,636 probes placed on
  rounding boundaries, 15,576 of which take the exact path.
- Identical output across five builds: contracting, `-ffp-contract=off`,
  `-ffast-math`, and two with worst-case error injected at the envelope's edge
  (log +/-8 ulp, y +/-1 ulp).
- Non-vacuous: the same injection changes the uncertified output on about 4,300
  of those probes.
- Negative control: shrinking the envelope to `2^-62` makes the injected build
  disagree and the test fail, so the test can fail.
- 0 of 100,000 realistic draws needed the slow path; about 3.6x faster than the
  reference mechanism, which calls MPFR for the log on every draw.

## Cost (`make bench`)

Per draw, 20M draws, B=800 and B=2^45 alike, GCC 16 -O2 on Apple Silicon (arm64):

| | ns/draw |
|---|---|
| reference mechanism (MPFR log on every call) | ~1,420-1,600 |
| uncertified, written naively (two divisions) | 15.3 |
| uncertified, same arithmetic as ZivSnap | 8.3-8.7 |
| **ZivSnap, fast path** | **5.9-9.1** |
| ZivSnap, always-exact mode (`snap_mechanism_exact`) | 920 |
| ZivSnap, slow path when taken | 2,100 |

- ZivSnap is ~160-250x faster than the reference and faster than a naive
  uncertified implementation. **The certification overhead is below what this
  benchmark can resolve.** Earlier runs measured +0.4 ns; after an unrelated change
  to the slow path the same fast path measured 2.5 ns *under* the uncertified
  baseline. Compiler code layout moves the result by more than the effect, so no
  overhead figure is claimed beyond "a few ns at most".
- The slow path is taken with probability about 2^-46 for any f and B, so its
  expected cost is negligible. It was cut from 4.3 us to 2.1 us by using one
  correctly rounded log at 64 bits (escalating to 128, 256 only if a draw is
  closer to a tie than the error bound) instead of two directed-rounding logs at
  128 bits, and by reusing the MPFR temporaries.
- **Always-exact mode** skips certification, so there is no branch whose outcome
  depends on f(D). It costs 920 ns/draw, which is still ~1.6x faster than the
  reference mechanism. Both modes return identical output (tested on every probe).

Three changes made this possible, and one mistake is worth recording. (1) Exact
reduction: `cf = Lambda*c_int + c_frac` holds without rounding when Lambda is a
power of two, so only `c_frac + noise` needs an error bound and the bound no longer
grows with |f|. Before it, at B=2^45 the slow path fired on **12.5%** of draws
(524 ns/draw); after, 0 in 20M. (2) One floor and multiplications by the exact
reciprocal in place of two divisions. (3) The cheaper slow path above. The
mistakes: a first benchmark compared against an uncertified path that still
divided, which made ZivSnap look faster than the thing it adds to; and a precise
"+5%" overhead that did not survive the next change.

## Limits that this does not remove

- **Timing.** The slow path is taken only when the noise lands near a rounding
  tie, which depends on `f(D)`. That is a data-dependent branch about 4 us longer
  than the common one. At probability 2^-46 it is a very weak channel, but the
  mechanism is not constant-time and no claim is made that it is.
- Numbers are from one machine and one compiler.

## What is and is not new

Not new: Ziv's rounding strategy for correctly rounded functions; filtered exact
arithmetic with a fast path and an exact fallback (Shewchuk, CGAL); Mironov's
snapping mechanism.

Claimed new, to be checked against the literature before it is repeated: applying
a certified error envelope to a differential-privacy noise mechanism so that its
output is invariant under compiler transformations, with the envelope chosen from
the signed-error analysis and validated by error injection at its edge.

## Limits

- Validated at one parameter regime (`B=800, lambda=1`), four values of `f`.
- Error injection stands in for transformations; it was not run against a real
  x87 build, which this arm64 host cannot produce.
- It matches the *ideal* mechanism. Its realized epsilon was then measured with
  the exact oracle: `docs/61-ideal-epsilon.md`. That is an empirical result at a
  handful of parameter points, not a proved bound.
