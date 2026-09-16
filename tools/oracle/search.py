"""Monotone boundary search over the ordering of doubles.

The preimage of each output atom is a contiguous interval of U* -- the structure
Mironov's proof itself relies on. So the oracle enumerates atom boundaries rather
than the ~2^62 doubles in (0,1), at ~62 bisection steps per boundary. The cost is
independent of how rare the privacy-relevant event is, which is the entire reason
an exact method is possible here at all (docs/20-oracle-design.md).
"""
import struct


def to_ordinal(x):
    """Position of a non-negative double in the sorted order of doubles.

    For non-negative doubles the IEEE-754 bit pattern is itself monotone, so the
    pattern *is* the ordinal. Bisecting on it halves a count of representable
    values rather than an interval width, which is what bounds the search at ~62
    steps instead of unbounded halving.
    """
    if not x >= 0.0:
        raise ValueError("ordinals are defined for non-negative doubles: %r" % x)
    return struct.unpack("<Q", struct.pack("<d", x))[0]


def from_ordinal(n):
    return struct.unpack("<d", struct.pack("<Q", n))[0]


def bisect_boundary(fn, lo, hi):
    """Smallest double u in (lo, hi] with fn(u) != fn(lo).

    Requires fn to be monotone, so that {u : fn(u) == fn(lo)} is a contiguous
    prefix of [lo, hi]. `probe.is_monotone` checks that precondition per build --
    if it fails, this search is invalid and the fallback is exhaustive
    enumeration on reduced parameters.
    """
    a, b = to_ordinal(lo), to_ordinal(hi)
    if a >= b:
        raise ValueError("empty or inverted range: [%r, %r]" % (lo, hi))
    base = fn(lo)
    if fn(hi) == base:
        raise ValueError("endpoints agree (%r): no boundary in [%r, %r]"
                         % (base, lo, hi))
    # Invariant: fn(from_ordinal(a)) == base and fn(from_ordinal(b)) != base.
    while b - a > 1:
        mid = (a + b) // 2
        if fn(from_ordinal(mid)) == base:
            a = mid
        else:
            b = mid
    return from_ordinal(b)


def atom_segments(mech, f, B, lam, Lam, S, u_min, u_max):
    """Partition [u_min, u_max) into contiguous runs of constant output.

    Returns [(output, lo, hi)] with hi exclusive, tiling the interval exactly:
    segments[i].hi == segments[i+1].lo, first lo == u_min, last hi == u_max.
    That tiling is what makes the mass accounting a subtraction -- each atom's
    probability is just hi - lo as an exact rational.
    """
    if not u_min < u_max:
        raise ValueError("empty range: [%r, %r)" % (u_min, u_max))

    def out(u):
        return mech.snap(f, B, lam, Lam, S, u)

    last = from_ordinal(to_ordinal(u_max) - 1)   # largest double below u_max
    segments = []
    lo = u_min
    current = out(lo)
    while True:
        if out(last) == current:
            # Output is constant from lo all the way to the top of the range.
            segments.append((current, lo, u_max))
            return segments
        boundary = bisect_boundary(out, lo, last)
        segments.append((current, lo, boundary))
        lo = boundary
        current = out(lo)
