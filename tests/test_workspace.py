"""The editor's file operations. The important tests are the refusals: nothing may read, write, rename or delete
outside the workspace, whatever path the request names."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import workspace as W  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name).resolve()
        self.root = self.base / "proj"
        self.root.mkdir()
        (self.root / "src").mkdir()
        (self.root / "src" / "a.c").write_text("int a;\n")
        (self.root / "Makefile").write_text("all:\n\t@echo hi\n")
        self.secret = self.base / "secret.txt"                 # OUTSIDE the workspace
        self.secret.write_text("TOP SECRET")
        self.ws = W.Workspace(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def status(self, fn, *a, **k):
        try:
            fn(*a, **k)
        except W.WorkspaceError as e:
            return e.status
        return 200


class Confinement(Base):
    BAD = ["../secret.txt", "src/../../secret.txt", "..", "/etc/passwd", "C:\\Windows\\win.ini", "C:/x", "src/..\\..\\secret.txt",
           "a\x00b"]

    def test_every_operation_refuses_paths_outside_the_workspace(self):
        for bad in self.BAD:
            for name, fn in (("read", lambda b: self.ws.read(b)), ("list", lambda b: self.ws.list(b)),
                             ("write", lambda b: self.ws.write(b, "x")), ("create", lambda b: self.ws.create(b, "file")),
                             ("rename", lambda b: self.ws.rename("Makefile", b)), ("rename-src", lambda b: self.ws.rename(b, "z")),
                             ("delete", lambda b: self.ws.delete(b))):
                self.assertIn(self.status(fn, bad), (400, 403), "%s(%r) was not refused" % (name, bad))
        self.assertEqual(self.secret.read_text(), "TOP SECRET")
        self.assertTrue((self.root / "Makefile").exists())

    def test_a_symlink_that_points_outside_is_not_followed(self):
        try:
            os.symlink(self.secret, self.root / "leak.txt")
            os.symlink(self.base, self.root / "escape")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        self.assertEqual(self.status(self.ws.read, "leak.txt"), 403)
        self.assertEqual(self.status(self.ws.list, "escape"), 403)
        self.assertEqual(self.status(self.ws.write, "escape/new.txt", "x"), 403)
        self.assertEqual(self.status(self.ws.write, "leak.txt", "overwritten"), 403)
        self.assertEqual(self.secret.read_text(), "TOP SECRET")
        listed = {e["name"]: e for e in self.ws.list("")}
        self.assertTrue(listed["leak.txt"]["outside"] and listed["escape"]["outside"])

    def test_a_symlink_can_be_removed_without_touching_its_target(self):
        try:
            os.symlink(self.secret, self.root / "leak.txt")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are not available")
        self.ws.delete("leak.txt")
        self.assertEqual(self.secret.read_text(), "TOP SECRET")
        self.assertFalse(os.path.lexists(self.root / "leak.txt"))

    def test_dots_and_empty_parts_are_harmless(self):
        self.assertEqual(self.ws.read("./src//a.c")["content"], "int a;\n")

    def test_the_root_of_a_drive_cannot_be_a_workspace(self):
        self.assertEqual(self.status(W.Workspace, Path(self.root.anchor)), 400)
        self.assertEqual(self.status(W.Workspace, self.base / "nope"), 404)


class Reading(Base):
    def test_text_round_trips_and_reports_its_line_ending(self):
        (self.root / "w.txt").write_bytes(b"a\r\nb\r\n")
        r = self.ws.read("w.txt")
        self.assertEqual((r["content"], r["eol"]), ("a\nb\n", "crlf"))
        self.ws.write("w.txt", "a\nb\nc\n", eol=r["eol"], mtime=r["mtime"])
        self.assertEqual((self.root / "w.txt").read_bytes(), b"a\r\nb\r\nc\r\n")      # not silently converted to LF

    def test_a_bom_is_preserved(self):
        (self.root / "b.txt").write_bytes(b"\xef\xbb\xbfhi\n")
        r = self.ws.read("b.txt")
        self.assertTrue(r["bom"] and r["content"] == "hi\n")
        self.ws.write("b.txt", "hello\n", bom=True)
        self.assertEqual((self.root / "b.txt").read_bytes(), b"\xef\xbb\xbfhello\n")

    def test_binary_and_non_utf8_files_are_refused_not_corrupted(self):
        (self.root / "x.bin").write_bytes(b"\x00\x01\x02binary")
        (self.root / "latin.txt").write_bytes("caf\xe9".encode("latin-1"))
        self.assertEqual(self.status(self.ws.read, "x.bin"), 415)
        self.assertEqual(self.status(self.ws.read, "latin.txt"), 415)

    def test_a_huge_file_is_refused(self):
        (self.root / "big.txt").write_bytes(b"a" * (W.MAX_FILE + 1))
        self.assertEqual(self.status(self.ws.read, "big.txt"), 413)
        self.assertEqual(self.status(self.ws.write, "big2.txt", "a" * (W.MAX_FILE + 1)), 413)

    def test_a_folder_is_not_a_file(self):
        self.assertEqual(self.status(self.ws.read, "src"), 400)
        self.assertEqual(self.status(self.ws.list, "Makefile"), 400)
        self.assertEqual(self.status(self.ws.read, "missing.txt"), 404)


class JavaScriptSafety(Base):
    def test_mtime_survives_a_trip_through_a_javascript_number_type(self):
        """Regression, found by running the real page: nanosecond timestamps exceed 2**53, JavaScript rounds a JSON
        number that large, and the server then refused every save as a conflict."""
        r = self.ws.read("Makefile")
        self.assertIsInstance(r["mtime"], str)
        as_js_number = int(float(int(r["mtime"])))                    # what a browser does to a JSON number
        self.assertNotEqual(as_js_number, int(r["mtime"]), "the test needs a timestamp too big for a double")
        self.ws.write("Makefile", "x", mtime=r["mtime"])                # the string form round-trips exactly
        self.assertEqual((self.root / "Makefile").read_text(), "x")


class Writing(Base):
    def test_a_save_replaces_the_file_atomically_and_keeps_its_mode(self):
        p = self.root / "run.sh"
        p.write_text("#!/bin/sh\n")
        p.chmod(0o755)
        self.ws.write("run.sh", "#!/bin/sh\necho hi\n")
        self.assertEqual(p.read_text(), "#!/bin/sh\necho hi\n")
        if os.name != "nt":
            self.assertTrue(os.access(p, os.X_OK))
        self.assertEqual([f for f in os.listdir(self.root) if f.startswith(".fma-save-")], [])

    def test_a_change_on_disk_since_opening_is_a_conflict_unless_forced(self):
        r = self.ws.read("Makefile")
        (self.root / "Makefile").write_text("changed elsewhere\n")
        os.utime(self.root / "Makefile", ns=(int(r["mtime"]) + 5_000_000_000,) * 2)
        self.assertEqual(self.status(self.ws.write, "Makefile", "mine", mtime=r["mtime"]), 409)
        self.assertEqual((self.root / "Makefile").read_text(), "changed elsewhere\n")
        self.ws.write("Makefile", "mine", mtime=r["mtime"], force=True)
        self.assertEqual((self.root / "Makefile").read_text(), "mine")

    def test_a_new_file_can_be_written_in_an_existing_folder_only(self):
        self.ws.write("src/new.c", "x")
        self.assertEqual(self.status(self.ws.write, "nofolder/new.c", "x"), 404)


class Structure(Base):
    def test_create_folders_and_files_including_nested(self):
        self.ws.create("docs", "dir")
        self.ws.create("docs/notes.md", "file")
        self.assertEqual([(e["name"], e["type"]) for e in self.ws.list("docs")], [("notes.md", "file")])
        self.assertEqual(self.status(self.ws.create, "docs", "dir"), 409)
        self.assertEqual(self.status(self.ws.create, "x/y/z.txt", "file"), 404)

    def test_bad_names_are_refused(self):
        for n in ("a:b", "a|b", "a?b", "con", "nul.txt", "x.", ".."):
            self.assertIn(self.status(self.ws.create, n, "file"), (400, 403), n)     # "a:b" reads as a drive path: also refused

    def test_rename_and_move(self):
        self.ws.rename("src/a.c", "src/b.c")
        self.ws.rename("src/b.c", "b.c")
        self.assertTrue((self.root / "b.c").exists())
        self.assertEqual(self.status(self.ws.rename, "b.c", "Makefile"), 409)
        self.assertEqual(self.status(self.ws.rename, "src", "src/inner"), 400)
        self.assertEqual(self.status(self.ws.rename, "", "x"), 400)

    def test_delete_moves_to_the_trash_and_can_be_recovered(self):
        out = self.ws.delete("src")
        self.assertFalse((self.root / "src").exists())
        self.assertTrue((self.root / out["trash"] / "a.c").exists())
        self.assertEqual(self.status(self.ws.delete, ""), 400)

    def test_listing_sorts_folders_first_and_hides_noise(self):
        (self.root / ".git").mkdir()
        (self.root / ".build").mkdir()
        (self.root / "__pycache__").mkdir()
        (self.root / "zeta").mkdir()
        names = [e["name"] for e in self.ws.list("")]
        self.assertEqual(names, ["src", "zeta", "Makefile"])

    def test_files_lists_everything_for_the_path_matcher(self):
        self.assertEqual(sorted(self.ws.files()), ["Makefile", "src/a.c"])


class Choosing(Base):
    def test_browse_lists_folders_only_and_flags_projects(self):
        (self.base / "other").mkdir()
        (self.base / "other" / "Makefile").write_text("x:\n")
        r = W.browse(str(self.base))
        names = {d["name"]: d for d in r["dirs"]}
        self.assertEqual(set(names), {"proj", "other"})                    # secret.txt is a file: not listed
        self.assertTrue(names["other"]["makefile"] and names["proj"]["makefile"])
        self.assertEqual(r["parent"], str(self.base.parent))

    def test_browse_hides_dot_folders_unless_asked(self):
        (self.base / ".hidden").mkdir()
        self.assertNotIn(".hidden", [d["name"] for d in W.browse(str(self.base))["dirs"]])
        self.assertIn(".hidden", [d["name"] for d in W.browse(str(self.base), hidden=True)["dirs"]])

    def test_browse_a_file_or_a_missing_folder_is_an_error(self):
        self.assertEqual(self.status(W.browse, str(self.secret)), 404)
        self.assertEqual(self.status(W.browse, str(self.base / "nope")), 404)

    def test_new_project_from_each_template(self):
        for t in W.TEMPLATES:
            dest = W.new_project(str(self.base), "p-" + t, t)
            self.assertEqual(sorted(os.listdir(dest)), sorted(W.TEMPLATES[t]["files"]))
        self.assertIn("hello.c", os.listdir(self.base / "p-c"))

    def test_new_project_refuses_bad_input(self):
        self.assertEqual(self.status(W.new_project, str(self.base), "../evil", "empty"), 400)
        self.assertEqual(self.status(W.new_project, str(self.base), "x", "nope"), 400)
        self.assertEqual(self.status(W.new_project, str(self.base / "missing"), "x", "empty"), 404)
        self.assertEqual(self.status(W.new_project, str(self.base), "proj", "empty"), 409)      # exists and is not empty

    def test_recents_are_remembered_newest_first_and_missing_ones_dropped(self):
        os.environ["FMA_CONFIG"] = str(self.base / "cfg" / "w.json")
        try:
            gone = self.base / "gone"
            gone.mkdir()
            W.remember(gone)
            W.remember(self.root)
            self.assertEqual([r["name"] for r in W.recents()], ["proj", "gone"])
            gone.rmdir()
            self.assertEqual([r["name"] for r in W.recents()], ["proj"])
        finally:
            del os.environ["FMA_CONFIG"]


if __name__ == "__main__":
    unittest.main()
