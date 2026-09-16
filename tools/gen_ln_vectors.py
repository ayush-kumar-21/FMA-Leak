#!/usr/bin/env python3
"""Regenerate tests/ln_vectors.h -- correctly-rounded ln reference values.

Deliberately uses CPython's `decimal` (libmpdec) rather than MPFR, so the Phase 1
test of assumption #2 does not validate MPFR against MPFR. The nearest double is
chosen by exact Fraction comparison against the neighbours, so no floating-point
rounding is trusted anywhere in the reference path.

    python3 tools/gen_ln_vectors.py      # rewrites tests/ln_vectors.h
"""
import math
import random
from decimal import Decimal, getcontext
from fractions import Fraction as F

getcontext().prec = 80


def correctly_rounded_ln(x):
    """The double nearest to ln(x), decided exactly."""
    exact = F(Decimal(x).ln())          # ~80 significant digits
    guess = math.log(x)                 # start from libm, then correct it
    for _ in range(4):
        lo, hi = math.nextafter(guess, -math.inf), math.nextafter(guess, math.inf)
        dg, dlo, dhi = abs(F(guess) - exact), abs(F(lo) - exact), abs(F(hi) - exact)
        if dlo < dg:
            guess = lo
        elif dhi < dg:
            guess = hi
        else:
            break
    return guess


def main():
    random.seed(11)
    vals = [0.5, 0.25, 0.75, 0.9, 0.99, 1.0]
    vals += [math.nextafter(1.0, 0.0), math.nextafter(0.5, 0.0)]
    vals += [random.random() for _ in range(240)]
    vals += [1.0 - 2.0 ** -e for e in range(2, 30)]   # near 1: cancellation is worst
    vals = sorted({v for v in vals if 0.0 < v <= 1.0})

    rows = [(v, correctly_rounded_ln(v)) for v in vals]
    disagree = sum(1 for v, cr in rows if cr != math.log(v))
    print(f"vectors: {len(rows)}")
    print(f"where this platform's math.log differs from correctly-rounded: {disagree}")

    with open("tests/ln_vectors.h", "w", newline="\n") as f:
        f.write(
            "/* GENERATED -- do not edit. tools/gen_ln_vectors.py\n"
            "   Correctly-rounded ln reference computed with CPython's decimal\n"
            "   (libmpdec) at 80 digits, nearest double chosen by exact Fraction\n"
            "   comparison. Deliberately NOT MPFR, so the test does not validate\n"
            "   the implementation against itself. */\n"
            "#ifndef LN_VECTORS_H\n#define LN_VECTORS_H\n"
            "typedef struct { double x, ln; } ln_vec;\n"
            "static const ln_vec LN_VECTORS[] = {\n")
        for v, cr in rows:
            f.write("    { %s, %s },\n" % (float.hex(v), float.hex(cr)))
        f.write("};\n"
                "#define LN_VECTORS_N (sizeof(LN_VECTORS)/sizeof(LN_VECTORS[0]))\n"
                "#endif\n")
    print("wrote tests/ln_vectors.h")


if __name__ == "__main__":
    main()
