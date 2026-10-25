"""Bridge to the compiled mechanism.

The oracle measures the BINARY, not a model of it. ctypes loads whichever
configuration `make lib` produced -- contraction on or off, any `-march`, any
`-O` level, x87, fast-math -- and calls the same entry points. Changing the
configuration under test is a rebuild, not a code change, which is exactly the
differential-compilation axis Phase 3 needs.

Reimplementing the arithmetic here instead would let the model drift from the
binary. That is the defect this project reports in smartnoise-core, and it is
not one to repeat in the tool that reports it.
"""
import ctypes
import os
import platform
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

_SUFFIX = {"Windows": ".dll", "Darwin": ".dylib"}.get(platform.system(), ".so")


def default_library():
    return ROOT / ".build" / ("libsnap" + _SUFFIX)


def _enable_dependency_lookup():
    """libsnap links MPFR and GMP. On Windows those live beside the compiler
    rather than on the default search path, so ctypes cannot find them unless
    the directory is registered explicitly."""
    if platform.system() != "Windows" or not hasattr(os, "add_dll_directory"):
        return
    cc = shutil.which("gcc") or shutil.which("clang")
    for candidate in (os.environ.get("MINGW_BIN"), cc and os.path.dirname(cc),
                      r"C:\msys64\mingw64\bin", r"C:\msys64\ucrt64\bin"):
        if candidate and Path(candidate).is_dir():
            try:
                os.add_dll_directory(candidate)
            except OSError:
                pass


class Mechanism:
    """One compiled configuration of the snapping mechanism."""

    def __init__(self, path):
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(
                "%s -- build it with `make lib` "
                "(ORACLE_CF selects the configuration under test)" % path)
        _enable_dependency_lookup()
        self._lib = ctypes.CDLL(str(path))
        d, i = ctypes.c_double, ctypes.c_int
        self._lib.snap_pre.restype = d
        self._lib.snap_pre.argtypes = [d, d, d, i, d]
        self._lib.snap_mechanism.restype = d
        self._lib.snap_mechanism.argtypes = [d, d, d, d, i, d]
        self._lib.snap_lambda_for.restype = d
        self._lib.snap_lambda_for.argtypes = [d]
        self._lib.ln_cr.restype = d
        self._lib.ln_cr.argtypes = [d]
        self.path = path

    @classmethod
    def load(cls, path=None):
        return cls(path or default_library())

    def pre(self, f, B, lam, S, U):
        """The pre-snap value. This is what the oracle bisects on."""
        return self._lib.snap_pre(f, B, lam, S, U)

    def snap(self, f, B, lam, Lam, S, U):
        return self._lib.snap_mechanism(f, B, lam, Lam, S, U)

    def lambda_for(self, lam):
        return self._lib.snap_lambda_for(lam)

    def ln(self, u):
        """The build's natural log. Named ln_cr in the source, but what it
        actually delivers is the configuration's business -- Phase 3 builds
        variants where it is deliberately not correctly rounded."""
        return self._lib.ln_cr(u)

    def close(self):
        """Unload the library. Needed before deleting it: Windows refuses to delete a loaded DLL. The object
        must not be used afterwards, so every handle to the library's functions is dropped first."""
        lib = self.__dict__.pop("_lib", None)
        self.__dict__.pop("_fn", None)                 # zivsnap's bound entry point
        if lib is None:
            return
        import _ctypes
        handle = lib._handle
        del lib
        if platform.system() == "Windows":
            _ctypes.FreeLibrary(handle)
        else:
            _ctypes.dlclose(handle)

    def __repr__(self):
        return "Mechanism(%s)" % self.path


def is_monotone(values, increasing=True):
    """Check a sampled sequence for monotonicity.

    Returns (ok, witness), where witness is (index, left, right) at the first
    break -- `index` being the position of the left element. A break is a
    FINDING, not a bug: it would mean a transformation destroyed the structure
    Mironov's proof relies on, and it invalidates the oracle's bisection.
    """
    for i in range(1, len(values)):
        left, right = values[i - 1], values[i]
        if (right < left) if increasing else (right > left):
            return False, (i - 1, left, right)
    return True, None
