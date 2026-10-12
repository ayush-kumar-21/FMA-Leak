"""The graph of an arbitrary workspace, from a real project laid out on disk."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import wsgraph as G  # noqa: E402
import workspace as W  # noqa: E402


def links(g):
    return {(l["source"], l["target"], l["why"]) for l in g["links"]}


class Project(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "src").mkdir()
        (self.root / "tests").mkdir()
        (self.root / "main.c").write_text('#include <stdio.h>\n#include "util.h"\nint main(void){return 0;}\n')
        (self.root / "util.h").write_text("int u(void);\n")
        (self.root / "src" / "util.c").write_text('#include "../util.h"\nint u(void){return 1;}\n')
        (self.root / "tools.py").write_text("import helper\nfrom helper import f\n")
        (self.root / "helper.py").write_text("def f(): pass\n")
        (self.root / "tests" / "test_helper.py").write_text("import helper\n")
        (self.root / "README.md").write_text("# Demo\n")
        (self.root / "Makefile").write_text(
            "CC ?= cc\n\nbuild: app  ## build everything\n\napp: main.c src/util.c\n\t$(CC) -o app main.c src/util.c\n\n"
            "run: app\n\t./app\n\ntest: build\n\tpython3 tests/test_helper.py\n\nall: build test\n\t$(MAKE) run\n\nclean:\n\trm -f app\n\n.PHONY: build run test all clean\n")
        self.g = G.build(self.root, W.Workspace(self.root).files())

    def tearDown(self):
        self.tmp.cleanup()

    def test_files_are_nodes_with_a_type(self):
        t = {n["id"]: n["type"] for n in self.g["nodes"]}
        self.assertEqual((t["main.c"], t["util.h"], t["tools.py"], t["README.md"], t["tests/test_helper.py"], t["Makefile"]),
                         ("src", "src", "tools", "docs", "tests", "root"))

    def test_each_target_is_a_node_and_the_first_is_the_default(self):
        tg = {n["id"]: n for n in self.g["nodes"] if n["type"] == "target"}
        self.assertEqual(set(tg), {"make:build", "make:app", "make:run", "make:test", "make:all", "make:clean"})
        self.assertTrue(tg["make:build"]["default"])
        self.assertEqual(self.g["targets"][0], "build")
        self.assertEqual(tg["make:build"]["desc"], "build everything")                 # the ## comment

    def test_target_dependencies_on_files_and_on_other_targets(self):
        L = links(self.g)
        self.assertIn(("make:app", "main.c", "depends on"), L)
        self.assertIn(("make:app", "src/util.c", "depends on"), L)
        self.assertIn(("make:run", "make:app", "depends on"), L)
        self.assertIn(("make:all", "make:build", "depends on"), L)

    def test_recipe_commands_link_to_the_files_they_name_and_make_invocations(self):
        L = links(self.g)
        self.assertIn(("make:test", "tests/test_helper.py", "runs"), L)
        self.assertIn(("make:all", "make:run", "invokes"), L)

    def test_includes_and_imports_between_files(self):
        L = links(self.g)
        self.assertIn(("main.c", "util.h", "includes"), L)
        self.assertIn(("src/util.c", "util.h", "includes"), L)                       # ../util.h resolves by name
        self.assertIn(("tools.py", "helper.py", "imports"), L)
        self.assertIn(("tests/test_helper.py", "helper.py", "imports"), L)

    def test_the_makefile_defines_its_targets(self):
        self.assertIn(("Makefile", "make:build", "defines"), links(self.g))

    def test_every_link_joins_two_real_nodes(self):
        ids = {n["id"] for n in self.g["nodes"]}
        self.assertTrue(all(l["source"] in ids and l["target"] in ids for l in self.g["links"]))

    def test_a_project_without_a_makefile_still_has_a_file_graph(self):
        (self.root / "Makefile").unlink()
        g = G.build(self.root, W.Workspace(self.root).files())
        self.assertEqual(g["targets"], [])
        self.assertIn(("main.c", "util.h", "includes"), links(g))

    def test_a_huge_project_is_truncated_not_stalled(self):
        many = ["f%d.txt" % i for i in range(G.MAX_FILES + 50)]
        g = G.build(self.root, many)
        self.assertTrue(g["truncated"])
        self.assertEqual(sum(1 for n in g["nodes"] if n["id"].startswith("f")), G.MAX_FILES)


class Parser(unittest.TestCase):
    def test_variables_special_targets_and_pattern_rules_are_not_targets(self):
        rules = G.parse_makefile("CC := gcc\n.PHONY: a\n%.o: %.c\n\t$(CC) -c $<\na: b c\n\t@echo hi\n")
        self.assertEqual([r["targets"] for r in rules], [["a"]])
        self.assertEqual(rules[0]["deps"], ["b", "c"])

    def test_several_targets_one_rule_and_continued_commands(self):
        rules = G.parse_makefile("a b: c\n\techo one \\\n\t  two\n")
        self.assertEqual(rules[0]["targets"], ["a", "b"])
        self.assertEqual(rules[0]["recipe"], ["echo one two"])

    def test_an_inline_recipe(self):
        self.assertEqual(G.parse_makefile("a: b ; echo hi\n")[0]["recipe"], ["echo hi"])


if __name__ == "__main__":
    unittest.main()
