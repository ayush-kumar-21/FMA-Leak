"""Compiler discovery: strict about names, honest about what each binary is.

The fake compilers below are shell scripts that answer --version / -dumpmachine /
-print-resource-dir. They cannot compile, so discovery must report them as found
but unusable, with a reason, rather than crash or silently drop them.
"""
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import compilers  # noqa: E402


def fake(dirpath, name, banner, triple="fake-linux-gnu", resource="/fake/res"):
    p = Path(dirpath) / name
    p.write_text('#!/bin/sh\ncase "$1" in\n  --version) echo "%s";;\n  -dumpmachine) echo %s;;\n'
                 '  -print-resource-dir|-print-libgcc-file-name) echo %s;;\n  *) echo "fake: cannot compile" >&2; exit 1;;\nesac\n'
                 % (banner, triple, resource))
    p.chmod(p.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return p


# The fake compilers are POSIX shell scripts, which a native Windows Python cannot execute.
posix_only = unittest.skipIf(os.name == "nt", "fake compilers are shell scripts")


@posix_only
class Names(unittest.TestCase):
    def test_only_c_compiler_drivers_match(self):
        with tempfile.TemporaryDirectory() as d:
            good = ["gcc", "gcc-99", "clang-98", "cc", "x86_64-linux-gnu-gcc-12",
                    "arm-none-eabi-gcc", "tcc", "icx"]
            bad = ["gcc-ar", "gcc-nm-16", "gcc-ranlib", "tccutil", "ccmake", "clang-format",
                   "clang-tidy", "clangd", "g++-99", "clang++", "ccache", "distcc", "cc1", "notes.txt"]
            for n in good + bad:
                fake(d, n, "x")
            got = {n for n, _ in compilers._candidates([d])}
            self.assertEqual(sorted(got), sorted(good))

    def test_non_executables_are_ignored(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "gcc-77").write_text("not executable")
            self.assertEqual(compilers._candidates([d]), [])


@posix_only
class Identity(unittest.TestCase):
    def test_vendor_comes_from_the_banner_not_the_file_name(self):
        """Apple ships clang under the name `gcc`. The name must not decide."""
        with tempfile.TemporaryDirectory() as d:
            fake(d, "gcc", "Apple clang version 21.0.0 (clang-2100.0.1)", resource="/fake/apple")
            fake(d, "clang-98", "clang version 98.0.0", resource="/fake/llvm")
            fake(d, "gcc-99", "gcc (Fake) 99.1.0", resource="/fake/gcc")
            found = {Path(r["path"]).name: r for r in compilers.discover([d], flags=[]) if Path(r["path"]).parent == Path(d)}
            self.assertEqual(found["gcc"]["vendor"], "Apple clang")
            self.assertEqual(found["clang-98"]["vendor"], "clang")
            self.assertEqual(found["gcc-99"]["vendor"], "GCC")
            self.assertEqual(found["gcc-99"]["version"], "99.1.0")
            self.assertEqual(found["gcc-99"]["triple"], "fake-linux-gnu")

    def test_a_compiler_that_cannot_build_is_listed_unusable_with_a_reason(self):
        with tempfile.TemporaryDirectory() as d:
            fake(d, "gcc-99", "gcc (Fake) 99.1.0")
            r = [x for x in compilers.discover([d], flags=[]) if Path(x["path"]).parent == Path(d)][0]
            self.assertFalse(r["usable"])
            self.assertIn("cannot compile", r["reason"])

    def test_names_for_one_toolchain_collapse_into_one_entry(self):
        """cc, clang and llvm-gcc that forward to the same install are one choice."""
        with tempfile.TemporaryDirectory() as d:
            for n in ("cc", "clang-1", "llvm-gcc"):
                fake(d, n, "clang version 1.0.0", resource="/fake/same")
            fake(d, "clang-2", "clang version 1.0.0", resource="/fake/other")
            mine = [x for x in compilers.discover([d], flags=[]) if Path(x["path"]).parent == Path(d)]
            self.assertEqual(len(mine), 2)
            merged = [x for x in mine if len(x["aliases"]) > 1][0]
            self.assertEqual(sorted(merged["aliases"]), ["cc", "clang-1", "llvm-gcc"])


class ThisMachine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.found = compilers.discover()

    def test_finds_at_least_one_usable_compiler(self):
        if not self.found:
            self.skipTest("no C compiler on this machine")
        self.assertTrue(any(r["usable"] for r in self.found), [r["reason"] for r in self.found])

    def test_every_entry_says_what_it_can_do(self):
        for r in self.found:
            for key in ("id", "name", "vendor", "version", "triple", "path", "command", "aliases", "usable"):
                self.assertIn(key, r)
            if r["usable"]:
                self.assertIsInstance(r["contracts"], bool)     # the project's own question, answered
            else:
                self.assertTrue(r["reason"])

    def test_ids_are_unique_and_stable(self):
        ids = [r["id"] for r in self.found]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, [r["id"] for r in compilers.discover()])


if __name__ == "__main__":
    unittest.main()
