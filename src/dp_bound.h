/* DP_BOUND marks an expression whose floating-point arithmetic an eps-DP proof bounds, so the
   dp-bound LLVM pass (tools/llvm/DpBound.cpp) can check what the compiler did to it.

   Without -DDP_CHECK the macros are the identity: the generated code is exactly what it was before
   they were added. With -DDP_CHECK the tag is a call the pass reads and then removes, so the
   program still needs no extra symbol and runs the same; build it only with the plugin loaded:
       clang -DDP_CHECK -fpass-plugin=.build/dpbound.dll ...

   DP_BOUND(e)         e is a proof-bounded value; the pass reports what happened to its arithmetic.
   DP_BOUND_OPS(e, n)  the proof models at most n roundings in e; the pass errors if the source rounds more. */
#ifndef DP_BOUND_H
#define DP_BOUND_H

#ifdef DP_CHECK
double __dp_bound(double, int) __attribute__((const, nothrow));
double __dp_bound_ops(double, int, int) __attribute__((const, nothrow));
#define DP_BOUND(e)        __dp_bound((e), __LINE__)
#define DP_BOUND_OPS(e, n) __dp_bound_ops((e), __LINE__, (n))
#else
#define DP_BOUND(e)        (e)
#define DP_BOUND_OPS(e, n) (e)
#endif

#endif
