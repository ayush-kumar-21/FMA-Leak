"""The exact realized-epsilon oracle.

Given a compiled mechanism and a neighbouring dataset pair, compute the epsilon
that binary actually realizes -- exactly, from the arithmetic that executes, with
no sampling and no confidence intervals.

Day 0 proved sampling cannot work here: the privacy-relevant event has
probability ~1e-16 per draw, and F3 measured 473,223 perturbed intermediates
producing zero changed outputs. The oracle does not sample that event. It decides
it, for every atom, at a cost independent of how rare the event is.
"""
from collections import namedtuple
from fractions import Fraction as F

from . import measure, search

#: The floor of the draw -- no double below this is positive.
SMALLEST_POSITIVE = 5e-324

Result = namedtuple("Result", "ratio worst_atom atoms_d atoms_dprime holes")


def atom_distribution(mech, f, B, lam, Lam=None,
                      u_min=SMALLEST_POSITIVE, u_max=1.0):
    """Exact probability of each output atom, for one dataset.

    S is uniform over {-1, +1}, so each sign branch is searched separately and
    the two are averaged. Every probability is a Fraction -- the mass of a
    contiguous run of doubles is the exact difference of its endpoints, so there
    is nothing here for a rounding error to enter.
    """
    if Lam is None:
        Lam = mech.lambda_for(lam)
    atoms = {}
    for S in (+1, -1):
        segments = search.atom_segments(mech, f, B, lam, Lam, S, u_min, u_max)
        for out, lo, hi in segments:
            atoms[out] = atoms.get(out, F(0)) + F(1, 2) * measure.interval_mass(lo, hi)
    return atoms


def realized_epsilon(mech, f_d, f_dprime, B, lam, Lam=None,
                     u_min=SMALLEST_POSITIVE, u_max=1.0):
    """The epsilon the compiled binary realizes on this neighbouring pair.

    `ratio` is the largest likelihood ratio as an exact Fraction; epsilon itself
    is ln(ratio), bracketed by `measure.ln_bounds`. Keeping the ratio rational
    means the reported number stays auditable rather than being the end of a
    chain of floating-point steps.
    """
    if Lam is None:
        Lam = mech.lambda_for(lam)
    p = atom_distribution(mech, f_d, B, lam, Lam, u_min, u_max)
    q = atom_distribution(mech, f_dprime, B, lam, Lam, u_min, u_max)
    ratio, worst = measure.epsilon(p, q)
    holes = measure.find_holes(p, q) + measure.find_holes(q, p)
    return Result(ratio, worst, p, q, holes)
