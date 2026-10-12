"""The rules editor's engine, against the real `make`, and the endpoint that exposes it.

The endpoint runs arbitrary commands, so the tests that matter most are the refusals: no token, wrong token and a
foreign Host header must not reach the engine at all."""
import http.client
import json
import shutil
import sys
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import graph  # noqa: E402
import plat  # noqa: E402
import rules  # noqa: E402

MAKE = plat.make_program()
HAVE_MAKE = bool(shutil.which(MAKE))


def run(text, goals=(), **kw):
    kw.setdefault("include", False)
    return list(rules.execute(text=text, goals=list(goals), make=MAKE, root=ROOT, match=graph.tracer(), **kw))


def kinds(evs, k):
    return [e for e in evs if e["type"] == k]


class Parse(unittest.TestCase):
    def test_rules_dependencies_and_the_default_goal(self):
        g = rules.parse_graph("a: b c\n\techo a\n\nb:\n\techo b\n")
        self.assertEqual(g["goal"], "a")
        self.assertEqual({(e["from"], e["to"]) for e in g["edges"]}, {("b", "a"), ("c", "a")})
        self.assertEqual({n["id"]: n["kind"] for n in g["nodes"]}, {"a": "rule", "b": "rule", "c": "file"})

    def test_assignments_and_special_targets_are_not_rules(self):
        g = rules.parse_graph("CC := gcc\n.PHONY: a\nOUT ?= x\nx: VAR = 1\na:\n\ttrue\n")
        self.assertEqual([n["id"] for n in g["nodes"]], ["a"])

    def test_project_targets_are_recognised(self):
        g = rules.parse_graph("mine: test probe\n\ttrue\n", project_targets={"test", "probe"})
        self.assertEqual({n["id"]: n["kind"] for n in g["nodes"]}["test"], "project")

    def test_a_dependency_list_can_continue_on_the_next_line(self):
        g = rules.parse_graph("all: one \\\n  two\n\ttrue\n")
        self.assertEqual({e["from"] for e in g["edges"]}, {"one", "two"})

    def test_order_only_prerequisites_are_dependencies_too(self):
        g = rules.parse_graph("a: b | dir\n\ttrue\n")
        self.assertEqual({e["from"] for e in g["edges"]}, {"b", "dir"})


class Inject(unittest.TestCase):
    def test_one_marker_before_the_first_recipe_line_of_each_rule(self):
        out, omap = rules.inject("a:\n\tx\n\ty\nb:\n\tz\n")
        self.assertEqual(out.count(rules.MARK), 2)
        self.assertLess(out.index(rules.MARK), out.index("\tx"))
        self.assertIn("__fma_ready", out)

    def test_the_line_map_points_back_at_the_editor(self):
        text = "# c\na:\n\tx\n\ty\nb:\n\tz\n"
        out, omap = rules.inject(text)
        for g, line in enumerate(out.split("\n")[:-1], 1):
            if line == "\tz":
                self.assertEqual(omap[g - 1], 6)

    def test_an_inline_recipe_is_moved_onto_its_own_line_so_it_can_be_marked(self):
        out, _ = rules.inject("a: ; echo hi\n")
        self.assertIn("\techo hi", out)
        self.assertEqual(out.count(rules.MARK), 1)

    def test_a_rule_without_a_recipe_gets_no_marker(self):
        out, _ = rules.inject("a: b\nb:\n\techo b\n")
        self.assertEqual(out.count(rules.MARK), 1)

    def test_goals_that_would_change_what_make_does_are_refused(self):
        for bad in ("-f", "--eval=x", "VAR=1", "a b", "$(x)", "a;rm"):
            self.assertTrue(rules.check_goals([bad]), bad)
        self.assertEqual(rules.check_goals(["a", "dir/file.o", "my-rule_2"]), [])


@unittest.skipUnless(HAVE_MAKE, "make is not installed")
class Execute(unittest.TestCase):
    def test_the_path_follows_dependency_order(self):
        evs = run("a: b\n\t@echo A\nb: c\n\t@echo B\nc:\n\t@echo C\n", ["a"])
        self.assertEqual([e["name"] for e in kinds(evs, "target")], ["c", "b", "a"])
        self.assertEqual(kinds(evs, "done")[0]["code"], 0)

    def test_each_command_is_attributed_to_its_rule(self):
        evs = run("a:\n\t@echo one\n\t@echo two\nb: a\n\t@echo three\n", ["b"], shell=plat.trace_shell(ROOT))
        steps = [(e["target"], e["cmd"]) for e in kinds(evs, "step")]
        self.assertEqual(steps, [("a", "echo one"), ("a", "echo two"), ("b", "echo three")])

    def test_two_goals_run_in_the_order_given(self):
        evs = run("x:\n\t@echo x\ny:\n\t@echo y\n", ["y", "x"])
        self.assertEqual([e["name"] for e in kinds(evs, "target")], ["y", "x"])

    def test_the_default_goal_is_the_first_rule(self):
        evs = run("first:\n\t@echo f\nsecond:\n\t@echo s\n")
        self.assertEqual([e["name"] for e in kinds(evs, "target")], ["first"])

    def test_a_dry_run_executes_nothing_but_shows_the_path(self):
        flag = ROOT / ".build" / "test_rules_flag"
        flag.unlink(missing_ok=True)
        evs = run("a:\n\ttouch .build/test_rules_flag\n", ["a"], dry=True)
        self.assertFalse(flag.exists())
        self.assertEqual([e["name"] for e in kinds(evs, "target")], ["a"])
        self.assertEqual(kinds(evs, "step")[0]["cmd"], "touch .build/test_rules_flag")

    def test_spaces_instead_of_a_tab_is_reported_on_the_editor_line(self):
        """The most common Makefile mistake. The generated file has extra lines, so the number make prints is wrong
        unless it is mapped back."""
        evs = run("# my rules\n\nfirst:\n    echo oops\n", ["first"])
        d = kinds(evs, "diag")[0]
        self.assertEqual(d["line"], 4)
        self.assertIn("missing separator", d["text"])
        self.assertNotEqual(kinds(evs, "done")[0]["code"], 0)

    def test_a_failing_command_stops_the_run_and_says_so(self):
        evs = run("a:\n\t@false\nb: a\n\t@echo never\n", ["b"])
        self.assertEqual([e["name"] for e in kinds(evs, "target")], ["a"])
        self.assertNotEqual(kinds(evs, "done")[0]["code"], 0)

    def test_commands_make_runs_while_parsing_are_not_steps(self):
        """Regression: the project Makefile runs `uname` and `brew` through $(shell) as it is read. Those showed up as
        'steps' before the first rule."""
        evs = run("a:\n\t@echo hi\n", ["a"], include=True, shell=plat.trace_shell(ROOT))
        cmds = [e["cmd"] for e in kinds(evs, "step")]
        self.assertEqual(cmds, ["echo hi"])

    def test_the_project_makefile_can_be_included(self):
        evs = run("show:\n\t@echo OUT=$(OUT)\n", ["show"], include=True)
        self.assertIn("OUT=.build", [e["text"] for e in kinds(evs, "out")])

    def test_project_targets_appear_in_the_path_as_themselves(self):
        """Regression: their commands were lumped under '(prerequisites)' because only the editor's rules had markers."""
        evs = run("mine: test\n\t@echo after\n", ["mine"], include=True, shell=plat.trace_shell(ROOT))
        names = [e["name"] for e in kinds(evs, "target")]
        self.assertEqual(names[-2:], ["test", "mine"])
        under_test = [e["cmd"] for e in kinds(evs, "step") if e["target"] == "test"]
        self.assertTrue(any("test_snapping" in c for c in under_test), under_test)
        self.assertEqual([e for e in kinds(evs, "step") if e["target"] is None], [])

    def test_marking_the_project_makefile_does_not_change_what_it_runs(self):
        """The marked copy must run exactly the commands the original does."""
        import subprocess
        src = (ROOT / "Makefile").read_text(encoding="utf-8")
        gen, _ = rules.inject(src, ready=False)
        copy = ROOT / ".build" / "custom" / "equiv-test.mk"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(gen, encoding="utf-8", newline="\n")
        try:
            def cmds(mk):
                r = subprocess.run([MAKE, "-n", "-f", mk, "reproduce"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
                return [ln for ln in r.stdout.splitlines() if rules.MARK not in ln and not ln.startswith("make")]
            self.assertEqual(cmds("Makefile"), cmds(".build/custom/equiv-test.mk"))
            self.assertGreater(gen.count(rules.MARK), 10)
        finally:
            copy.unlink(missing_ok=True)

    def test_a_rule_may_depend_on_a_project_target(self):
        evs = run("mine: lib\n\t@echo after\n", ["mine"], include=True, gcc=None)
        self.assertIn("after", [e["text"] for e in kinds(evs, "out")])

    @staticmethod
    def alive(marker):
        """Is any process still running a command containing `marker`? (A unique sleep duration makes this exact.)"""
        import subprocess
        out = subprocess.run(["ps", "-axo", "command"], capture_output=True, text=True).stdout
        return [ln for ln in out.splitlines() if marker in ln and "ps -axo" not in ln]

    @unittest.skipIf(sys.platform == "win32", "uses POSIX sh and ps")
    def test_a_timeout_kills_the_whole_process_tree(self):
        t = time.time()
        evs = run("slow:\n\tsh -c 'sleep 4141' & sleep 4141\n", ["slow"], timeout=5)
        self.assertEqual(kinds(evs, "done")[0]["reason"], "timeout")
        self.assertLess(time.time() - t, 20)
        time.sleep(0.3)
        self.assertEqual(self.alive("sleep 4141"), [], "a grandchild survived the timeout")

    @unittest.skipIf(sys.platform == "win32", "uses POSIX sh and ps")
    def test_stop_kills_a_running_command_and_everything_it_started(self):
        out = []

        def go():
            out.extend(run("slow:\n\tsh -c 'sleep 4242' & sleep 4242\n", ["slow"]))
        th = threading.Thread(target=go)
        th.start()
        ids = []
        for _ in range(50):
            time.sleep(0.1)
            with rules._RUNS_LOCK:
                ids = list(rules._RUNS)
            if ids and self.alive("sleep 4242"):
                break
        self.assertTrue(self.alive("sleep 4242"), "the command never started")
        self.assertTrue(rules.stop(ids[0]))
        th.join(15)
        self.assertFalse(th.is_alive())
        self.assertEqual(kinds(out, "done")[0]["reason"], "stopped")
        time.sleep(0.3)
        self.assertEqual(self.alive("sleep 4242"), [], "a grandchild survived Stop")

    def test_runaway_output_is_cut_off(self):
        evs = run("spam:\n\t@yes | head -c 6000000\n", ["spam"])
        self.assertEqual(kinds(evs, "done")[0]["reason"], "output limit")

    def test_the_temporary_makefile_is_removed(self):
        folder = ROOT / ".build" / "custom"
        folder.mkdir(parents=True, exist_ok=True)
        before = set(folder.glob("run-*.mk"))
        run("a:\n\t@echo hi\n", ["a"], include=True)
        self.assertEqual(set(folder.glob("run-*.mk")) - before, set())

    def test_files_left_by_a_killed_run_are_swept_but_a_fresh_one_is_not(self):
        import os
        folder = ROOT / ".build" / "custom"
        folder.mkdir(parents=True, exist_ok=True)
        old, new = folder / "run-deadbeef0000.mk", folder / "run-feedface0000.mk"
        old.write_text("x"), new.write_text("x")
        os.utime(old, (time.time() - 7200, time.time() - 7200))
        try:
            run("a:\n\t@echo hi\n", ["a"])
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())                      # could be another run in progress
        finally:
            new.unlink(missing_ok=True)

    def test_a_second_run_is_refused_while_the_first_is_using_the_build_folder(self):
        lock = threading.Lock()
        lock.acquire()
        evs = run("a:\n\t@echo hi\n", ["a"], lock=lock)
        self.assertEqual(evs[0]["type"], "error")

    def test_nothing_to_run_is_an_error_not_the_whole_project(self):
        evs = run("# only a comment\n", [], include=True)
        self.assertEqual(evs[0]["type"], "error")


class Endpoint(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), graph.H)
        cls.port = cls.srv.server_port
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def post(self, path, headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        c.request("POST", path, body=json.dumps(body or {}), headers=headers or {})
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r.status, data

    def test_no_token_cannot_run_commands(self):
        flag = ROOT / ".build" / "endpoint_flag"
        flag.unlink(missing_ok=True)
        st, _ = self.post("/custom/run", body={"rules": "a:\n\ttouch .build/endpoint_flag\n", "goals": ["a"]})
        self.assertEqual(st, 403)
        self.assertFalse(flag.exists())

    def test_wrong_token_and_foreign_host_are_refused(self):
        body = {"rules": "a:\n\t@echo x\n", "goals": ["a"]}
        self.assertEqual(self.post("/custom/run", {"X-FMA-Token": "nope"}, body)[0], 403)
        self.assertEqual(self.post("/custom/run", {"X-FMA-Token": graph.TOKEN, "Host": "evil.example"}, body)[0], 403)
        self.assertEqual(self.post("/custom/stop", {"X-FMA-Token": "nope"}, {"id": "x"})[0], 403)

    def test_malformed_requests_are_rejected_not_run(self):
        h = {"X-FMA-Token": graph.TOKEN}
        self.assertEqual(self.post("/custom/run", h, {"rules": 5})[0], 400)
        self.assertEqual(self.post("/custom/run", h, {"rules": "a:\n", "goals": "a"})[0], 400)
        self.assertEqual(self.post("/custom/run", h, {"rules": "a:\n", "cc": "no-such-compiler"})[0], 404)

    @unittest.skipUnless(HAVE_MAKE, "make is not installed")
    def test_with_the_token_it_runs_and_streams_the_path(self):
        st, data = self.post("/custom/run", {"X-FMA-Token": graph.TOKEN},
                             {"rules": "a: b\n\t@echo A\nb:\n\t@echo B\n", "goals": ["a"], "include": False})
        evs = [json.loads(x) for x in data.splitlines()]
        self.assertEqual(st, 200)
        self.assertEqual([e["name"] for e in evs if e["type"] == "target"], ["b", "a"])


if __name__ == "__main__":
    unittest.main()
