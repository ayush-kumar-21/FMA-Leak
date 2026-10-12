"""The graph of any workspace: its files, how they refer to each other, and its Makefile's targets.

    build(root, files, describe)  ->  {"nodes": [...], "links": [...]}   (the shape the graph page already draws)

Nodes are the workspace's files plus one node per Makefile target (id `make:<name>`, which is also the Run button).
Links are: #include and local Python imports between files; a target depending on a file or on another target; a
target's commands mentioning a file; and `$(MAKE) other` invoking another target. File ids are workspace-relative
paths, the same ids tools/graph.py's command matcher reports, so a running command lights up the file it touched.

It reads files, so it is bounded: at most MAX_FILES file nodes (the first ones in walk order), and only the root
Makefile is parsed. Pure with respect to the file list it is given; it never runs anything.
"""
import re
from pathlib import Path

MAX_FILES = 400
CODE = {".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".rs", ".go", ".java", ".cs", ".swift", ".kt", ".js", ".ts", ".tsx", ".jsx"}
SCRIPT = {".py", ".sh", ".bat", ".ps1", ".rb", ".pl", ".lua", ".mk"}
DOCS = {".md", ".txt", ".rst", ".adoc"}
MAKEFILES = ("Makefile", "GNUmakefile", "makefile")
_RULE = re.compile(r"^([^\s#:=\t\\$%][^:=#$%]*?)\s*:(?![:=])\s*(.*)$")
_ASSIGN = re.compile(r"^\s*[\w.]+\s*[:+?!]?=")
_WORD = re.compile(r"[\w./+-]+")


def file_type(rel):
    p = Path(rel)
    name, ext = p.name.lower(), p.suffix.lower()
    if re.match(r"^test[_-]|[_-]tests?\.|^tests?$", name) or any(part.lower() in ("test", "tests") for part in p.parts[:-1]):
        return "tests"
    if ext in CODE:
        return "src"
    if ext in SCRIPT:
        return "tools"
    if ext in DOCS or name in ("readme", "license", "changelog"):
        return "docs"
    return "root"


def parse_makefile(text):
    """[(targets, deps, recipe_lines, comment)] in file order. Variable assignments and special targets are skipped."""
    rules, cur, cont = [], None, False
    for raw in text.split("\n"):
        line = raw.rstrip("\r")
        if cont:
            if cur is not None:
                cur["recipe"][-1] += " " + line.strip().rstrip("\\")
            cont = line.rstrip().endswith("\\")
            continue
        if line.startswith("\t"):
            if cur is not None:
                body = line[1:].lstrip("@-+ ").strip()
                if body:
                    cur["recipe"].append(body.rstrip("\\").strip())
                cont = line.rstrip().endswith("\\")
            continue
        m = _RULE.match(line)
        if m and not _ASSIGN.match(m.group(2)):
            targets = [t for t in m.group(1).split() if not t.startswith(".") and "%" not in t and "$" not in t]
            rest, comment = m.group(2), ""
            if "##" in rest:
                rest, comment = rest.split("##", 1)
            rest = rest.split("#", 1)[0].split(";", 1)[0]
            deps = [d for d in rest.replace("|", " ").split() if "$" not in d and "%" not in d]
            cur = {"targets": targets, "deps": deps, "recipe": [], "comment": comment.strip()}
            if m.group(2).split("#", 1)[0].count(";"):                 # an inline recipe: `a: b ; cmd`
                inline = m.group(2).split("#", 1)[0].split(";", 1)[1].strip()
                if inline:
                    cur["recipe"].append(inline)
            if targets:
                rules.append(cur)
            else:
                cur = None
        elif line.strip() and not line.lstrip().startswith("#"):
            cur = None
    return rules


def build(root, files, describe=None):
    root = Path(root)
    truncated = len(files) > MAX_FILES
    files = list(files)[:MAX_FILES]
    fileset = set(files)
    nodes, edges = {}, set()
    for f in files:
        nodes[f] = {"id": f, "label": Path(f).name, "type": file_type(f), "desc": (describe(root / f) if describe else "")}
    by_name = {}
    for f in files:
        by_name.setdefault(Path(f).name, []).append(f)
    by_stem = {Path(f).stem: f for f in files if f.endswith(".py")}

    def link(a, b, why):
        if a != b and a in nodes and b in nodes:
            edges.add((a, b, why))

    def resolve(token, here=""):
        t = token.strip("\"'`()[]{},;")
        if t in fileset:
            return t
        if here and (here + "/" + t) in fileset:
            return here + "/" + t
        cands = by_name.get(Path(t).name, [])
        return cands[0] if len(cands) == 1 and "/" not in t.strip("./") else None

    # references between source files
    for f in files:
        ext = Path(f).suffix.lower()
        if ext not in (".c", ".h", ".cc", ".cpp", ".cxx", ".hpp", ".py"):
            continue
        try:
            text = (root / f).read_text(encoding="utf-8", errors="ignore")[:200_000]
        except OSError:
            continue
        here = str(Path(f).parent).replace("\\", "/")
        here = "" if here == "." else here
        if ext == ".py":
            for m in re.finditer(r"^\s*(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))", text, re.M):
                for mod in ([m.group(1)] if m.group(1) else [x.strip().split(" as ")[0] for x in m.group(2).split(",")]):
                    stem = mod.split(".")[-1]
                    if stem in by_stem:
                        link(f, by_stem[stem], "imports")
        else:
            for m in re.finditer(r'#\s*include\s+"([^"]+)"', text):
                link(f, resolve(m.group(1), here) or "", "includes")

    # the Makefile
    mk = next((m for m in MAKEFILES if m in fileset), None)
    targets = []
    if mk:
        try:
            rules = parse_makefile((root / mk).read_text(encoding="utf-8", errors="ignore"))
        except OSError:
            rules = []
        names = {t for r in rules for t in r["targets"]}
        for r in rules:
            for t in r["targets"]:
                tid = "make:" + t
                first = r["recipe"][0] if r["recipe"] else ""
                desc = r["comment"] or (("runs: " + first[:120]) if first else "groups other targets")
                if tid not in nodes:
                    nodes[tid] = {"id": tid, "label": "make " + t, "type": "target", "desc": desc}
                    targets.append(t)
                    if len(targets) == 1:
                        nodes[tid]["default"] = True
                for d in r["deps"]:
                    if d in names:
                        edges.add((tid, "make:" + d, "depends on"))
                    elif d in fileset:
                        edges.add((tid, d, "depends on"))
                for cmd in r["recipe"]:
                    for m in re.finditer(r"\$\((?:MAKE)\)\s+(?:-\w+\s+\S+\s+)*([\w.-]+)", cmd):
                        if m.group(1) in names and m.group(1) != t:
                            edges.add((tid, "make:" + m.group(1), "invokes"))
                    for w in _WORD.findall(cmd):
                        hit = resolve(w)
                        if hit:
                            edges.add((tid, hit, "runs"))
        link(mk, "make:" + targets[0], "defines") if targets else None
        for t in targets[1:]:
            link(mk, "make:" + t, "defines")
    edges = {e for e in edges if e[0] in nodes and e[1] in nodes}
    return {"nodes": list(nodes.values()), "links": [{"source": a, "target": b, "why": w} for a, b, w in sorted(edges)],
            "truncated": truncated, "makefile": mk, "targets": targets}
