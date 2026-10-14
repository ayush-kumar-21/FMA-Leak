# 70 -- comparison with existing work, and the Phase 6 literature check

PLAN 6d asked: *has the support mismatch, ZivSnap's approach, or a signed-error compiler pass been published?*
(The plan referred to this file as existing; it was not in the repository, so it is written here.)

**How to read the result.** Seven web searches on 2026-10-15, three of them in the search tool's thorough mode, plus fetches
of the abstract pages that would open. I could read abstracts and search summaries, not full texts: the ACM copy of the
2024 paper returned 403, and the Tumult paper's PDF was unreadable to the fetch tool. *"I did not find it" is not "it
does not exist."* A reviewer should search again before the novelty claims are repeated in print.

## What the check found

| claim | found published? | closest prior work | status |
|---|---|---|---|
| **Support mismatch inside Mironov's Theorem 1 conditions** (docs/30, docs/74) | **Not found** | Mironov 2012 proves the theorem and discusses the snapping mechanism's side conditions; I found no source that states them insufficient | open; this is the claim most worth a careful literature pass |
| **The exact ceiling `B ~ 372 lambda`** (docs/74) | **Not found** | the same | open |
| **ZivSnap: output independent of the compiler** (docs/60) | **Not found** as a design | correctly rounded libms (Ziv's strategy) are classical; discrete exact samplers (Canonne-Kamath-Steinke 2020, SampCert) avoid floats entirely | the *combination* looks unpublished; each ingredient is not |
| **A signed-error criterion for transformations preserving a DP proof** (docs/12) | **Not found** | Gazeau, Miller and Palamidessi (2014; title as I recall it) study how finite precision degrades DP and give conditions for an approximate version to survive; they do not sign transformation error | open |
| **A compiler pass that checks it** (docs/71, 72) | **Not found** | translation-validation work for FP optimisations in LLVM: Alive-FP, LifeJacket, and a 2025 Rocq/Verified-LLVM proof of FMA contraction for `a*b+c`. None targets a privacy property | the apparatus exists; the privacy-proof target does not appear to |
| **Mironov's attack on a "secure-sampled" Laplace** (docs/73) | **Partly**, see below | Mironov 2012; Holohan & Braghin 2021; Holohan, Braghin & Suliman 2024 | **do not claim as new** |

## Prior work that overlaps, ranked by how much it should change our claims

1. **Holohan, Braghin and Suliman, "Securing Floating-Point Arithmetic for Noise Addition" (CCS 2024).** The follow-up
   by the authors of the 4-uniform sampler. A search summary of it says it presents "Mantissa Bit Manipulation" and
   includes a case where, for location `mu = 1`, the distribution's non-uniformity could let an attacker tell one
   location from another. **That reads like the attack docs/73 measured on the 2021 sampler** (outputs at input 0 that
   input 1 cannot produce). I could not open the paper. Until someone reads it, docs/73's finding should be described
   as *a measurement of that weakness on the shipped library*, not as a discovery, and the disclosure question (docs/41)
   should assume the authors know.
2. **Haney et al. (Tumult Labs), "Precision-based attacks and interval refining" (arXiv:2207.13793, 2022).** Reports
   precision-based attacks on open-source DP libraries, including diffprivlib, SmartNoise Core and OpenDP, and a fix. It
   overlaps docs/40 and docs/73 in kind. I did not read it, so I cannot say whether it covers the final subtraction
   (docs/73) or the snapping bound (docs/74); the abstract does not mention snapping.
3. **"Widespread Underestimation of Sensitivity in Differentially Private Libraries and How to Fix It" (arXiv:2207.10635,
   2022; authors not checked).** Finite-precision error pushing sensitivity above its stated value. **This is the same class as docs/40's
   defect 3** (diffprivlib's shift inflating sensitivity above 1); that defect is therefore *not novel in kind*. I read
   a summary only.
4. **Mironov (2012).** The snapping mechanism and its proof. docs/74 corrects how far its side condition reaches; that is
   a statement about his theorem's conditions, and should be put to him or to the DP-library maintainers as a question
   before it is put in print as an error.
5. **Gazeau et al. (2014); Canonne, Kamath, Steinke (2020); de Medeiros et al., SampCert (2024).** Different answers to
   the same problem: bound the damage, or avoid floating point.

## Where the project's contribution stands after Phase 6

* **Holds up (not found elsewhere):** the signed criterion stated as a rule over *transformations* of a proof's
  rounding bounds; the exact oracle over compiled binaries; the LLVM pass as a check of that criterion; the exact
  support condition and its factor-of-two correction; ZivSnap as a compiler-independent mechanism.
* **Weaker than we wrote:** diffprivlib's `Laplace` finding (docs/73) and the shift/scale finding (docs/40 defect 3) have
  close prior art; both are best presented as *measurements*.
* **The two defects we reported as new** (smartnoise-core's `eta` gap and tie direction; diffprivlib's `np.log`
  fallback) were not touched by this search and still need the same check before disclosure (docs/41).

## What was not searched

Full texts; other languages; the DP-verification literature beyond SampCert (e.g. proof assistants for floating-point
DP); work on `-ffast-math` and DP in ML training libraries (PyTorch, JAX); a patent search beyond one listing for the
2024 authors.

## Method precedent we concede (unchanged)

BMOA for differential compilation with binary-level attribution; Geimer & Maurice for compilers breaking a security
property. Both are positioned in docs/51.

## Sources

* Mironov, "On Significance of the Least Significant Bits For Differential Privacy" (CCS 2012): <https://www.microsoft.com/en-us/research/wp-content/uploads/2012/10/lsbs.pdf>
* Holohan & Braghin, "Secure Random Sampling in Differential Privacy" (2021): <https://arxiv.org/abs/2107.10138>
* Holohan, Braghin, Suliman, "Securing Floating-Point Arithmetic for Noise Addition" (CCS 2024): <https://dl.acm.org/doi/10.1145/3658644.3690347> (not opened; 403)
* Haney et al., "Precision-based attacks and interval refining": <https://arxiv.org/abs/2207.13793>
* "Widespread Underestimation of Sensitivity in Differentially Private Libraries": <https://arxiv.org/abs/2207.10635>
* Gazeau, Miller, Palamidessi, finite-precision semantics and differential privacy (2014 draft): <https://www.lix.polytechnique.fr/~dale/papers/gazeau-draft-2014.pdf>
* Canonne, Kamath, Steinke, "The Discrete Gaussian for Differential Privacy": <https://arxiv.org/abs/2004.00010>
* de Medeiros et al., "Verified Foundations for Differential Privacy" (SampCert): <https://arxiv.org/abs/2412.01671>
* "Are We There Yet? Timing and Floating-Point Attacks on Differential Privacy Systems": <https://arxiv.org/abs/2112.05307>
* "Towards Verified Compilation of Floating-point Optimization in Scientific Computing Programs": <https://arxiv.org/abs/2509.09019>
* Alive-FP: <https://people.cs.rutgers.edu/~sn349/papers/alive-fp-sas16.pdf>; LifeJacket: <https://dl.acm.org/doi/10.1145/2931021.2931024>
