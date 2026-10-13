"""ZivSnap and the uncertified fast path, shaped like `probe.Mechanism`.

The oracle needs one thing from a mechanism: `snap(f, B, lam, Lam, S, u)`. Giving
ZivSnap that same face means the SAME measurement code that audited the reference
build audits the certified one -- no second oracle, so no way for the comparison
to favour the new algorithm by measuring it differently.
"""
import ctypes

from .probe import Mechanism


class _Variant(Mechanism):
    symbol = None

    def __init__(self, path):
        super().__init__(path)
        d, i = ctypes.c_double, ctypes.c_int
        fn = getattr(self._lib, self.symbol)
        fn.restype = d
        self._fn = fn
        fn.argtypes = self.argtypes = self._argtypes()

    def _argtypes(self):
        d, i = ctypes.c_double, ctypes.c_int
        return [d, d, d, d, i, d]

    def snap(self, f, B, lam, Lam, S, U):
        return self._fn(f, B, lam, Lam, S, U)


class ZivSnap(_Variant):
    """The certified mechanism: equals the ideal real-arithmetic mechanism."""
    symbol = "snap_mechanism_zs"

    def _argtypes(self):
        d, i = ctypes.c_double, ctypes.c_int
        return [d, d, d, d, i, d, ctypes.POINTER(i)]

    def snap(self, f, B, lam, Lam, S, U):
        return self._fn(f, B, lam, Lam, S, U, None)


class Uncertified(_Variant):
    """The same fast path with no certification: what plain libm code does."""
    symbol = "snap_mechanism_fast"
