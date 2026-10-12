"""The /fs/* endpoints. They read and write files on this computer, so the tests that matter are the refusals."""
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import graph  # noqa: E402
import plat  # noqa: E402
import workspace  # noqa: E402

HAVE_MAKE = bool(shutil.which(plat.make_program()))


class Http(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.base = Path(cls.tmp.name).resolve()
        os.environ["FMA_CONFIG"] = str(cls.base / "cfg.json")
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), graph.H)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.saved_ws = graph.WS

    @classmethod
    def tearDownClass(cls):
        graph.WS = cls.saved_ws
        cls.srv.shutdown()
        cls.srv.server_close()
        os.environ.pop("FMA_CONFIG", None)
        cls.tmp.cleanup()

    def setUp(self):
        self.proj = self.base / "proj"
        shutil.rmtree(self.proj, ignore_errors=True)
        self.proj.mkdir()
        (self.proj / "Makefile").write_text("all:\n\t@echo hi\n")
        (self.base / "outside.txt").write_text("OUTSIDE")
        graph.WS = workspace.Workspace(self.proj)

    def call(self, path, body=None, token=True, headers=None):
        h = dict(headers or {})
        if token is True:
            h["X-FMA-Token"] = graph.TOKEN
        elif token:
            h["X-FMA-Token"] = token
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request("POST", path, body=json.dumps(body or {}), headers=h)
        r = c.getresponse()
        raw = r.read().decode()
        c.close()
        try:
            return r.status, json.loads(raw)
        except ValueError:
            return r.status, raw


class Refusals(Http):
    def test_no_token_wrong_token_or_foreign_host_never_touch_a_file(self):
        for kw in ({"token": False}, {"token": "nope"}, {"headers": {"Host": "evil.example"}}):
            for path, body in (("/fs/write", {"path": "x.txt", "content": "pwned"}), ("/fs/read", {"path": "Makefile"}),
                               ("/fs/delete", {"path": "Makefile"}), ("/fs/list", {"path": ""}),
                               ("/fs/browse", {"path": str(self.base)}), ("/fs/open", {"path": str(self.base)})):
                self.assertEqual(self.call(path, body, **kw)[0], 403, (path, kw))
        self.assertFalse((self.proj / "x.txt").exists())
        self.assertTrue((self.proj / "Makefile").exists())
        self.assertEqual(graph.WS.root, self.proj.resolve())

    def test_paths_outside_the_workspace_are_refused_over_http_too(self):
        for p in ("../outside.txt", str(self.base / "outside.txt"), "..", "a/../../outside.txt"):
            self.assertIn(self.call("/fs/read", {"path": p})[0], (400, 403), p)
            self.assertIn(self.call("/fs/write", {"path": p, "content": "x"})[0], (400, 403), p)
            self.assertIn(self.call("/fs/delete", {"path": p})[0], (400, 403), p)
        self.assertEqual((self.base / "outside.txt").read_text(), "OUTSIDE")

    def test_malformed_requests_are_rejected(self):
        self.assertEqual(self.call("/fs/write", {"path": "a.txt", "content": 5})[0], 400)
        self.assertEqual(self.call("/fs/read", {"path": 5})[0], 400)
        self.assertEqual(self.call("/fs/nope", {})[0], 404)
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/fs/state", body="[1,2]", headers={"X-FMA-Token": graph.TOKEN})
        self.assertEqual(c.getresponse().status, 400)

    def test_an_oversized_body_is_refused_before_it_is_read(self):
        big = "x" * (workspace.MAX_FILE * 2 + 10000)
        try:
            status = self.call("/fs/write", {"path": "big.txt", "content": big})[0]
        except (BrokenPipeError, ConnectionResetError):
            status = 413        # refused before the body was read, so the sender's connection is cut: still a refusal
        self.assertEqual(status, 413)
        self.assertFalse((self.proj / "big.txt").exists())


class GraphEndpoint(Http):
    def test_the_workspace_graph_needs_the_token_and_describes_the_open_folder(self):
        (self.proj / "hello.c").write_text("// hello\nint main(void){return 0;}\n")
        (self.proj / "Makefile").write_text("build: hello.c\n\tcc hello.c -o hello\n")
        self.assertEqual(self.call("/fs/graph", {}, token=False)[0], 403)
        st, g = self.call("/fs/graph")
        self.assertEqual(st, 200)
        ids = {n["id"] for n in g["nodes"]}
        self.assertTrue({"hello.c", "Makefile", "make:build"} <= ids)
        self.assertEqual(g["targets"], ["build"])
        self.assertNotIn("outside.txt", ids)                                  # nothing from outside the workspace


class Operations(Http):
    def test_read_write_and_conflict(self):
        st, r = self.call("/fs/read", {"path": "Makefile"})
        self.assertEqual((st, r["content"]), (200, "all:\n\t@echo hi\n"))
        st, w = self.call("/fs/write", {"path": "Makefile", "content": "all:\n\t@echo bye\n", "mtime": r["mtime"], "eol": r["eol"]})
        self.assertEqual(st, 200)
        (self.proj / "Makefile").write_text("someone else\n")
        os.utime(self.proj / "Makefile", ns=(int(w["mtime"]) + 9_000_000_000,) * 2)
        st, e = self.call("/fs/write", {"path": "Makefile", "content": "mine", "mtime": w["mtime"]})
        self.assertEqual(st, 409)
        self.assertEqual((self.proj / "Makefile").read_text(), "someone else\n")

    def test_tree_operations(self):
        self.assertEqual(self.call("/fs/create", {"path": "sub", "type": "dir"})[0], 200)
        self.assertEqual(self.call("/fs/create", {"path": "sub/a.txt", "type": "file"})[0], 200)
        st, r = self.call("/fs/list", {"path": "sub"})
        self.assertEqual([e["name"] for e in r["entries"]], ["a.txt"])
        self.assertEqual(self.call("/fs/rename", {"path": "sub/a.txt", "to": "sub/b.txt"})[0], 200)
        self.assertEqual(self.call("/fs/delete", {"path": "sub"})[0], 200)
        self.assertFalse((self.proj / "sub").exists())

    def test_switching_workspace_and_creating_a_project(self):
        other = self.base / "other"
        other.mkdir()
        st, r = self.call("/fs/open", {"path": str(other)})
        self.assertEqual((st, r["name"]), (200, "other"))
        self.assertEqual(graph.WS.root, other.resolve())
        st, r = self.call("/fs/new", {"parent": str(self.base), "name": "fresh", "template": "c"})
        self.assertEqual(st, 200)
        self.assertEqual(graph.WS.root, (self.base / "fresh").resolve())
        self.assertTrue((self.base / "fresh" / "hello.c").exists())
        self.assertEqual(self.call("/fs/new", {"parent": str(self.base), "name": "../x", "template": "c"})[0], 400)
        st, s = self.call("/fs/state")
        self.assertEqual(s["name"], "fresh")
        self.assertEqual(s["recents"][0]["name"], "fresh")
        self.assertEqual(self.call("/fs/open", {"path": str(self.base / "nope")})[0], 404)

    def test_browse_lists_folders_anywhere_but_never_files(self):
        st, r = self.call("/fs/browse", {"path": str(self.base)})
        self.assertEqual(st, 200)
        self.assertIn("proj", [d["name"] for d in r["dirs"]])
        self.assertNotIn("outside.txt", json.dumps(r))


@unittest.skipUnless(HAVE_MAKE, "make is not installed")
class RunningInAWorkspace(Http):
    def run_rules(self, text, goals=("all",), **kw):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=60)
        c.request("POST", "/custom/run", body=json.dumps({"rules": text, "goals": list(goals), **kw}), headers={"X-FMA-Token": graph.TOKEN})
        r = c.getresponse()
        evs = [json.loads(x) for x in r.read().decode().splitlines()]
        c.close()
        return evs

    def test_commands_run_in_the_workspace_and_leave_nothing_in_it(self):
        before = set(os.listdir(self.proj))
        (self.proj / "data.txt").write_text("42\n")
        evs = self.run_rules("all:\n\t@cat data.txt\n\t@pwd\n")
        out = [e["text"] for e in evs if e["type"] == "out"]
        self.assertEqual(out[0], "42")
        self.assertEqual(os.path.realpath(out[1]), str(self.proj.resolve()))
        self.assertEqual(set(os.listdir(self.proj)) - before, {"data.txt"})        # no .build/, no generated makefile

    def test_a_make_error_is_reported_with_the_files_own_name_and_line(self):
        evs = self.run_rules("# c\nall:\n    echo no tab\n", label="Makefile")
        d = [e for e in evs if e["type"] == "diag"]
        self.assertEqual((d[0]["line"], "missing separator" in d[0]["text"]), (3, True))

    def test_files_in_the_workspace_are_matched_to_commands(self):
        (self.proj / "src").mkdir()
        (self.proj / "src" / "main.c").write_text("int main(void){return 0;}\n")
        evs = self.run_rules("all:\n\t@echo compiling src/main.c\n", shell=None)
        steps = [e for e in self.run_rules("all:\n\t@echo compiling main.c\n") if e["type"] == "step"]
        self.assertTrue(any("src/main.c" in e["nodes"] for e in steps), steps)


if __name__ == "__main__":
    unittest.main()
