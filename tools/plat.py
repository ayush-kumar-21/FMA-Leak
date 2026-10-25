"""Everything that differs between Windows and the rest, in one place so it can be tested.

The project builds on Windows through MSYS2 (MinGW-w64 GCC + `make`, see README), so the UI has to run `make`,
find compilers whose DLLs live beside them, and not assume POSIX process behaviour. Each function takes the
current platform from is_windows() at call time, so tests can exercise the Windows branches anywhere.
"""
import functools
import os
import re
import shutil
import subprocess


def is_windows():
    return os.name == "nt"


def make_program():
    """MSYS2 and Git-for-Windows install `make`; MinGW's standalone one is `mingw32-make`."""
    for n in ("make", "mingw32-make", "gmake"):
        p = shutil.which(n)
        if p:
            return p
    return "make"


@functools.lru_cache(maxsize=8)
def make_is_msys(make):
    """MSYS make runs recipes through a POSIX sh and understands POSIX paths; mingw32-make does not. Current MSYS2
    builds report "Built for x86_64-pc-cygwin" rather than "...-msys", so either name counts."""
    try:
        r = subprocess.run([make, "--version"], capture_output=True, text=True, errors="replace", timeout=10)
        out = (r.stdout + r.stderr).lower()
        return "msys" in out or "cygwin" in out
    except (OSError, subprocess.TimeoutExpired):
        return False


def posix_path(p):
    """C:\\a\\b -> /c/a/b, the form MSYS make expects for a program named in SHELL=."""
    p = str(p)
    cyg = shutil.which("cygpath")
    if cyg:
        try:
            out = subprocess.run([cyg, "-u", p], capture_output=True, text=True, errors="replace", timeout=10).stdout.strip()
            if out:
                return out
        except (OSError, subprocess.TimeoutExpired):
            pass
    m = re.match(r"^([A-Za-z]):[\\/](.*)$", p)
    return "/%s/%s" % (m.group(1).lower(), m.group(2).replace("\\", "/")) if m else p.replace("\\", "/")


def trace_shell(root, make=None):
    """The wrapper that reports each recipe line, or None where it cannot work (so the run still happens,
    just without the step-by-step trace). On Windows it needs MSYS make and a POSIX sh."""
    ts = os.path.join(str(root), "tools", "trace-shell")
    if not is_windows():
        return ts
    if not shutil.which("sh") or not make_is_msys(make or make_program()):
        return None
    return posix_path(ts)


def make_var(path):
    """A compiler path as a make variable value: forward slashes on Windows (a backslash is an escape to
    make). Paths containing a space are rejected by the caller; the Makefiles do not quote $(GCC)."""
    return str(path).replace("\\", "/") if is_windows() else str(path)


def detached_popen_kwargs():
    """So a server we start outlives this app, on either family of OS."""
    if is_windows():
        return {"creationflags": getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


def env_with_dir_on_path(env, directory):
    """MinGW compilers and the programs they build load libmpfr/libgmp from their own folder; without it on
    PATH the probe program cannot start. Harmless elsewhere, so only done on Windows."""
    env = dict(env or {})
    if is_windows() and directory:
        env["PATH"] = str(directory) + os.pathsep + env.get("PATH", os.environ.get("PATH", ""))
    return env
