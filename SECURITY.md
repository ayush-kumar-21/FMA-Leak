# Security Policy

This is a security research project. It studies whether the arithmetic a
differential-privacy proof assumes is the arithmetic a compiler actually emits.
That means this policy has to cover two directions.

## 1. Reporting a problem in *this* repository

Our own results are the security-relevant artifact here. If you believe a
finding is wrong, report it — a wrong result in this repo is the defect.

Use **GitHub Security Advisories** (Security → Report a vulnerability) or open a
regular issue if the finding is not sensitive. Please include:

- the claim you think is wrong, quoted from the doc or commit that makes it;
- the command you ran and its full output;
- your toolchain: compiler and exact version, `-march`/`-mtune`, optimization
  level, OS, and CPU.

Toolchain detail is not boilerplate for this project — nearly every result here
is conditional on it.

## 2. Findings this project makes about *third-party* libraries

Phases 3 and 4 audit deployed DP libraries (OpenDP/smartnoise-core, IBM
diffprivlib, Harvard PSI/Covington, Google's DP library). We expect to find
implementations whose realized ε does not match their reported ε.

Our commitments:

- **Notify maintainers before publishing exploit-grade detail.** Structural
  observations already visible in public source may be discussed openly; a
  working distinguisher or a quantified privacy break goes to maintainers first.
- **90-day disclosure window** from first contact, extendable by agreement if a
  fix is in progress.
- **No exploit tooling against live deployments.** Everything here runs against
  local builds and published source.
- **Severity stated honestly, in both directions.** Where a defect is structural
  but not practically exploitable, we say so plainly rather than inflating it.
  See `PLAN.md` Phase 4.

If you maintain a library named in this repository and believe we have
mischaracterised your code, open an issue or contact the repository owner — we
will correct the record promptly and visibly.

## Scope

In scope: correctness of our results, our reference implementation, our oracle,
and our characterisation of third-party code.

Out of scope: vulnerabilities in GCC, Clang, MPFR, or crlibm themselves — report
those upstream. We study their observable behaviour; we do not claim defects in
them. FMA contraction in particular is **correct, standards-permitted compiler
behaviour**, and this project's day-0 result is that it is also *safe* for the
snapping mechanism. It is not a compiler bug and should not be reported as one.
