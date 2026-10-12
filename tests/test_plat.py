"""The Windows branches, exercised on any machine by pretending to be Windows.

This does NOT replace running on Windows (the CI job does that). It pins the decisions that are easy to get
wrong: path forms, when the step trace is safe to use, and what a MinGW compiler needs on PATH to run."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tests"))
import ai  # noqa: E402
import compilers  # noqa: E402
import plat  # noqa: E402


def as_windows(**which):
    """Patch is_windows() and shutil.which(name) -> which.get(name)."""
    return mock.patch.multiple(plat, is_windows=lambda: True), mock.patch.object(plat.shutil, "which", lambda n, *a, **k: which.get(n))


class Paths(unittest.TestCase):
    def test_drive_paths_become_msys_paths_without_cygpath(self):
        with mock.patch.object(plat.shutil, "which", lambda n, *a, **k: None):
            self.assertEqual(plat.posix_path(r"C:\Users\me\proj\tools\trace-shell"), "/c/Users/me/proj/tools/trace-shell")
            self.assertEqual(plat.posix_path("D:/x/y"), "/d/x/y")

    def test_make_variables_use_forward_slashes_on_windows_only(self):
        with mock.patch.object(plat, "is_windows", lambda: True):
            self.assertEqual(plat.make_var(r"C:\msys64\mingw64\bin\gcc.exe"), "C:/msys64/mingw64/bin/gcc.exe")
        with mock.patch.object(plat, "is_windows", lambda: False):
            self.assertEqual(plat.make_var("/usr/bin/gcc"), "/usr/bin/gcc")


class TraceShell(unittest.TestCase):
    def test_posix_always_uses_it(self):
        with mock.patch.object(plat, "is_windows", lambda: False):
            self.assertTrue(plat.trace_shell(ROOT).endswith("trace-shell"))

    def test_windows_without_a_posix_sh_does_not(self):
        w, wh = as_windows()
        with w, wh:
            self.assertIsNone(plat.trace_shell(ROOT, "make"))

    def test_windows_with_a_native_make_does_not(self):
        """mingw32-make cannot run a script named in SHELL=, so the run proceeds without the step trace."""
        w, wh = as_windows(sh="C:/msys64/usr/bin/sh.exe")
        with w, wh, mock.patch.object(plat, "make_is_msys", lambda m: False):
            self.assertIsNone(plat.trace_shell(ROOT, "mingw32-make"))

    def test_windows_with_msys_make_gets_a_posix_path(self):
        w, wh = as_windows(sh="C:/msys64/usr/bin/sh.exe")
        with w, wh, mock.patch.object(plat, "make_is_msys", lambda m: True), \
                mock.patch.object(plat, "posix_path", lambda p: "/c/proj/tools/trace-shell"):
            self.assertEqual(plat.trace_shell(ROOT, "make"), "/c/proj/tools/trace-shell")


class RulesOnWindows(unittest.TestCase):
    """The rules editor kills a whole process tree. On Windows that is `taskkill /T`, not a POSIX process group."""

    def test_a_new_process_group_is_requested_on_windows_and_a_session_elsewhere(self):
        import rules
        with mock.patch.object(plat, "is_windows", lambda: True):
            self.assertIn("creationflags", rules._popen_kwargs())
            self.assertNotIn("start_new_session", rules._popen_kwargs())
        with mock.patch.object(plat, "is_windows", lambda: False):
            self.assertEqual(rules._popen_kwargs(), {"start_new_session": True})

    def test_windows_kills_the_tree_with_taskkill(self):
        import rules
        calls = []
        fake = mock.Mock(pid=4321)
        with mock.patch.object(plat, "is_windows", lambda: True), \
                mock.patch.object(rules.subprocess, "run", lambda cmd, **k: calls.append(cmd)):
            rules._kill(fake)
        self.assertEqual(calls, [["taskkill", "/F", "/T", "/PID", "4321"]])


class WindowsMemoryQuery(unittest.TestCase):
    def test_memorystatusex_is_64_bytes_on_every_platform(self):
        """GlobalMemoryStatusEx rejects any other length. A first draft used c_ulong, which is 4 bytes on Windows
        and 8 elsewhere, so it measured 64 on the machine it was written on and would have been 56 on Windows."""
        import ctypes
        import ai
        self.assertEqual(ctypes.sizeof(ai.memorystatusex()), 64)


class Processes(unittest.TestCase):
    def test_a_started_server_is_detached_the_right_way_for_each_os(self):
        with mock.patch.object(plat, "is_windows", lambda: False):
            self.assertEqual(plat.detached_popen_kwargs(), {"start_new_session": True})
        with mock.patch.object(plat, "is_windows", lambda: True):
            k = plat.detached_popen_kwargs()
            self.assertIn("creationflags", k)
            self.assertNotIn("start_new_session", k)       # POSIX-only: ignored or rejected on Windows

    def test_a_mingw_compiler_directory_is_put_on_path_on_windows_only(self):
        with mock.patch.object(plat, "is_windows", lambda: True):
            env = plat.env_with_dir_on_path({"PATH": "C:/other"}, "C:/msys64/mingw64/bin")
            self.assertTrue(env["PATH"].startswith("C:/msys64/mingw64/bin" + os.pathsep))
        with mock.patch.object(plat, "is_windows", lambda: False):
            self.assertEqual(plat.env_with_dir_on_path({"A": "1"}, "/x"), {"A": "1"})


class CompilerListing(unittest.TestCase):
    def test_msvc_is_listed_as_unsupported_with_a_reason(self):
        with mock.patch.object(plat, "is_windows", lambda: True), \
                mock.patch.object(compilers.shutil, "which", lambda n, *a, **k: r"C:\VS\cl.exe" if n == "cl" else None), \
                mock.patch.object(compilers, "_run", lambda *a, **k: (0, "Microsoft (R) C/C++ Optimizing Compiler Version 19.40.33811 for x64\n")):
            (e,) = compilers.msvc_entry()
        self.assertFalse(e["usable"])
        self.assertEqual(e["version"], "19.40.33811")
        self.assertIn("not supported", e["reason"])

    def test_no_msvc_entry_off_windows(self):
        with mock.patch.object(plat, "is_windows", lambda: False):
            self.assertEqual(compilers.msvc_entry(), [])

    @unittest.skipIf(os.name == "nt", "the fake compiler is a shell script")
    def test_a_compiler_whose_path_has_a_space_is_unusable_not_silently_broken(self):
        from test_compilers import fake
        with tempfile.TemporaryDirectory() as d:
            sub = Path(d) / "has space"
            sub.mkdir()
            fake(sub, "gcc-99", "gcc (Fake) 99.1.0", resource="/fake/spaced")
            (r,) = [x for x in compilers.discover([str(sub)], flags=[]) if Path(x["path"]).parent == sub]
        self.assertFalse(r["usable"])
        self.assertIn("space", r["reason"])


if __name__ == "__main__":
    unittest.main()
