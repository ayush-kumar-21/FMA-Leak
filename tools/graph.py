#!/usr/bin/env python3
"""Project graph + live runner.  Usage: python3 tools/graph.py  -> http://localhost:8777

Scans the repo for nodes (files, make targets, phases) and edges (imports,
#includes, Makefile references, doc cross-references), serves them as a force
graph, and runs whitelisted `make` targets, streaming output to the page.
"""
import ast, json, os, re, secrets, shutil, subprocess, sys, threading
from urllib.parse import parse_qs, urlparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import ai, compilers, plat, rules, workspace, wsgraph
PORT = int(os.environ.get("PORT", 8777))
SKIP = {".git", ".build", "__pycache__", "node_modules"}
TARGETS = ["test", "probe", "signed", "oracle", "check", "matrix", "certified", "bench", "reproduce"]  # whitelist
PHASE_OF = {"00": 0, "12": 0, "10": 1, "11": 1, "20": 2, "21": 2, "30": 3, "40": 4, "41": 4, "50": 5, "51": 5}


def kind(rel):
    p = Path(rel)
    if p.parts[0] in ("src", "tests", "docs", "experiments", "tools"):
        return p.parts[0]
    return "root"


def describe(path):
    """One line saying what the file is, from its own docstring/comment/heading."""
    if path.suffix == ".docx":
        return "Course proposal (Word document)"
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    if path.suffix == ".py":
        try:
            doc = ast.get_docstring(ast.parse(text))
            if doc:
                return " ".join(doc.split("\n\n")[0].split())[:240]
        except SyntaxError:
            pass
    if path.suffix == ".md":
        m = re.search(r"^#\s+(.+)$", text, re.M)
        return m.group(1) if m else ""
    for line in text.splitlines()[:25]:
        s = line.strip()
        c_like = path.suffix in (".c", ".h")
        if s.startswith(("/*", "//", "*") if c_like else ("#",)) and not s.startswith("#!") and len(s.strip("/*# ")) > 8:
            return s.strip("/*# ").strip()[:240]
    return ""


def phases():
    out, n = {}, None
    for line in (ROOT / "PLAN.md").read_text(encoding="utf-8").splitlines():
        m = re.match(r"## Phase (\d)\s*[—-]*\s*(.*)", line)
        if m:
            n = int(m.group(1)); out[n] = {"title": m.group(2).strip(), "done": 0, "total": 0}
        elif n is not None and line.startswith("- ["):
            out[n]["total"] += 1
            out[n]["done"] += line.startswith("- [x]")
    return out


def build():
    files = sorted(
        p.relative_to(ROOT).as_posix()
        for p in ROOT.rglob("*")
        if p.is_file() and not (set(p.relative_to(ROOT).parts) & SKIP) and p.suffix not in (".o", ".pyc")
        and not p.name.startswith(".") and p.parent.name != ".build"
    )
    nodes = {f: {"id": f, "label": Path(f).name, "type": kind(f), "desc": describe(ROOT / f)} for f in files}
    for n, ph in phases().items():
        nodes["phase:%d" % n] = {"id": "phase:%d" % n, "label": "Phase %d" % n, "type": "phase",
                                 "desc": "%s  (%d/%d tasks done)" % (ph["title"], ph["done"], ph["total"]),
                                 "done": ph["done"], "total": ph["total"]}
    edges = set()
    by_stem = {Path(f).stem: f for f in files if f.endswith(".py")}
    by_name = {Path(f).name: f for f in files}

    def link(a, b, why):
        if a != b and a in nodes and b in nodes:
            edges.add((a, b, why))

    for f in files:
        text = (ROOT / f).read_text(encoding="utf-8", errors="ignore") if not f.endswith(".docx") else ""
        if f.endswith(".py") or f == "tools/dp-fp-check":
            for m in re.finditer(r"^\s*(?:from\s+(?:oracle\.)?(\w+)\s+import\s+([\w, ]+)|import\s+([\w, ]+))", text, re.M):
                mods = [m.group(1)] + [x.strip() for x in (m.group(2) or m.group(3)).split(",")]
                for mod in mods:
                    if mod in by_stem:
                        link(f, by_stem[mod], "imports")
        if f.endswith((".c", ".h")):
            for m in re.finditer(r'#include\s+"([^"]+)"', text):
                link(f, by_name.get(Path(m.group(1)).name, ""), "includes")
        if f.endswith(".md"):
            for m in re.finditer(r"[\w./-]+\.(?:py|c|h|sh|md)\b|tools/dp-fp-check", text):
                tgt = m.group(0)
                hit = tgt if tgt in nodes else by_name.get(Path(tgt).name)
                if hit:
                    link(f, hit, "mentions")
        m = re.match(r"docs/(\d\d)-", f)
        if m and m.group(1) in PHASE_OF:
            link(f, "phase:%d" % PHASE_OF[m.group(1)], "documents")
        # a test file exercises the module it is named after
        t = re.match(r"tests/test_(\w+)\.", f)
        if t and t.group(1) in by_stem:
            link(f, by_stem[t.group(1)], "tests")

    # Makefile targets: dependencies and the repo files their recipes touch
    mk = (ROOT / "Makefile").read_text(encoding="utf-8")
    target = None
    for line in mk.splitlines():
        m = re.match(r"^([a-z0-9_]+):(.*?)(?:##\s*(.*))?$", line)
        if m:
            target = "make:" + m.group(1)
            nodes[target] = {"id": target, "label": "make " + m.group(1), "type": "target",
                             "desc": (m.group(3) or "").strip() or "aggregate target"}
            for dep in m.group(2).split("|")[0].split():
                if re.fullmatch(r"[a-z0-9_]+", dep):
                    edges.add((target, "make:" + dep, "depends on"))
        elif target and line.startswith("\t"):
            for p in re.findall(r"(?:src|tests|tools|experiments)/[\w./-]+", line):
                p = p.rstrip("/")
                link(target, p if p in nodes else by_name.get(Path(p).name, ""), "runs")
            for tm in re.findall(r"\$\(MAKE\)\s+(?:-C \S+\s+)?([a-z0-9_ ]+?)(?:\s+ARCH|\s+GCC|$)", line):
                for t in tm.split():
                    if "make:" + t != target:
                        edges.add((target, "make:" + t, "invokes"))
            for t in re.findall(r"-p '(test_\w+\.py)'", line):
                link(target, "tests/" + t, "runs")
    # experiments/00_probe has its own Makefile; `make probe` descends into it
    link("make:probe", "experiments/00_probe/Makefile", "invokes")
    for p in re.findall(r"[\w.]+\.(?:c|py)\b", (ROOT / "experiments/00_probe/Makefile").read_text(encoding="utf-8")):
        link("experiments/00_probe/Makefile", "experiments/00_probe/" + p, "builds")
    for a, b in (("run.sh", "make:probe"), ("run.bat", "make:probe"), (".github/workflows/verify.yml", "run.sh")):
        link(a, b, "runs")
    # run.sh is the entry point for the demo
    for t in ("experiments/00_probe/signed_error.py", "tools/progress.sh", "PLAN.md"):
        link("run.sh", t, "runs")
    edges = {e for e in edges if e[0] in nodes and e[1] in nodes}
    return {"nodes": list(nodes.values()), "links": [{"source": a, "target": b, "why": w} for a, b, w in sorted(edges)]}


def find_gcc():
    for c in ("gcc-16", "gcc-15", "gcc-14", "gcc", "/opt/homebrew/bin/gcc-16"):
        path = shutil.which(c)
        if path and "clang" not in subprocess.run([path, "--version"], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.lower():
            return path
    return None


MARK = "@@TRACE@@ "


def tracer(ids=None):
    """cmd -> ids of the files that recipe line touches, matched by file name. `ids` are relative file paths: by
    default this project's graph nodes, or any workspace's files."""
    if ids is None:
        ids = [n["id"] for n in build()["nodes"] if n["type"] not in ("target", "phase")]
    pats = []
    for i in ids:
        base = Path(i).name
        # .c: also the built binary (.build/test_snapping), which has no extension
        stem = r"|[/\s]%s(?=\s|$)" % re.escape(Path(i).stem) if i.endswith(".c") else ""
        pats.append((i, re.compile(r"(?<![\w.-])%s(?![\w-])%s" % (re.escape(base), stem))))

    def match(cmd):
        hit = [i for i, rx in pats if rx.search(cmd)]
        for d in re.findall(r"-C\s+(\S+)", cmd):  # a recursive make descends into d/Makefile
            if d + "/Makefile" in ids:
                hit.append(d + "/Makefile")
        return hit
    return match


# Mutating endpoints (install Ollama, pull a model) need this per-launch secret, which only
# the page we serve contains. Without it, any web page open in the user's browser could POST
# to localhost and trigger an install.
TOKEN = secrets.token_urlsafe(24)
WS_LOCK = threading.Lock()
WS = workspace.Workspace(ROOT)          # the folder the editor works in; starts as this project
_cc_cache, _cc_lock = None, threading.Lock()
RUN_LOCK = threading.Lock()   # runs share .build/ (the Python tests load libraries from it), so one at a time


def get_compilers(refresh=False):
    global _cc_cache
    with _cc_lock:
        if _cc_cache is None or refresh:
            _cc_cache = compilers.discover()
        return _cc_cache


def cc_env(cc):
    """Environment that makes this compiler work: its SDK, and where MPFR lives."""
    env = dict(cc.get("env") or {})
    inc = [f[2:] for f in cc.get("flags", []) if f.startswith("-I")]
    lib = [f[2:] for f in cc.get("flags", []) if f.startswith("-L")]
    if inc:
        env["CPATH"] = os.pathsep.join(inc + [os.environ.get("CPATH", "")]).rstrip(os.pathsep)
    if lib:
        env["LIBRARY_PATH"] = os.pathsep.join(lib + [os.environ.get("LIBRARY_PATH", "")]).rstrip(os.pathsep)
    return env


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _local_host(self):
        # blocks DNS-rebinding: the Host header must name this machine
        return (self.headers.get("Host") or "").split(":")[0] in ("127.0.0.1", "localhost", "[::1]")

    def _json(self, status, obj):
        b = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store"); self.end_headers()
        self.wfile.write(b)

    def _fs(self, path, body):
        """/fs/*: the editor's file operations. Every one goes through Workspace, which refuses anything outside the
        open folder; the caller has already checked the token and Host."""
        global WS
        try:
            if path == "/fs/state":
                return self._json(200, {"root": str(WS.root), "name": WS.name, "isProject": WS.root == ROOT.resolve(), "project": str(ROOT.resolve()),
                                        "recents": workspace.recents(), "templates": {k: {"label": v["label"], "about": v["about"]}
                                                                                      for k, v in workspace.TEMPLATES.items()},
                                        "home": str(Path.home()), "sep": os.sep})
            if path == "/fs/graph":
                # the open workspace as a graph (files, includes/imports, Makefile targets), for the graph view
                ws = WS
                return self._json(200, wsgraph.build(ws.root, ws.files(), lambda p: describe(p)))
            if path == "/fs/browse":
                return self._json(200, workspace.browse(body.get("path") or None, bool(body.get("hidden"))))
            if path == "/fs/open":
                ws = workspace.Workspace(body.get("path", ""))
                with WS_LOCK:
                    WS = ws
                return self._json(200, {"root": str(ws.root), "name": ws.name, "recents": workspace.remember(ws.root)})
            if path == "/fs/new":
                dest = workspace.new_project(body.get("parent", ""), body.get("name", ""), body.get("template", ""))
                ws = workspace.Workspace(dest)
                with WS_LOCK:
                    WS = ws
                return self._json(200, {"root": str(ws.root), "name": ws.name, "recents": workspace.remember(ws.root)})
            ws = WS
            if path == "/fs/list":
                return self._json(200, {"path": body.get("path", ""), "entries": ws.list(body.get("path", ""))})
            if path == "/fs/read":
                return self._json(200, ws.read(body.get("path", "")))
            if path == "/fs/write":
                return self._json(200, ws.write(body.get("path", ""), body.get("content"), body.get("eol", "lf"),
                                                body.get("mtime"), bool(body.get("force")), bool(body.get("bom"))))
            if path == "/fs/create":
                return self._json(200, ws.create(body.get("path", ""), body.get("type", "")))
            if path == "/fs/rename":
                return self._json(200, ws.rename(body.get("path", ""), body.get("to", "")))
            if path == "/fs/delete":
                return self._json(200, ws.delete(body.get("path", "")))
            return self._json(404, {"error": "No such operation."})
        except workspace.WorkspaceError as e:
            return self._json(e.status, {"error": e.message})
        except OSError as e:
            return self._json(500, {"error": "%s: %s" % (type(e).__name__, e.strerror or e)})

    def _stream(self, events):
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson"); self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            for ev in events:
                self.wfile.write((json.dumps(ev) + "\n").encode()); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        u = urlparse(self.path)
        if not u.path.startswith(("/ai/", "/custom/", "/fs/")):
            self.send_error(404); return
        if not self._local_host() or not secrets.compare_digest(self.headers.get("X-FMA-Token", ""), TOKEN):
            self.send_error(403); return
        n = int(self.headers.get("Content-Length") or 0)
        limit = (workspace.MAX_FILE * 2 + 4096) if u.path == "/fs/write" else (1 << 20)
        if n > limit:
            self.send_error(413); return
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            self.send_error(400); return
        if not isinstance(body, dict):
            self.send_error(400); return
        if u.path.startswith("/fs/"):
            return self._fs(u.path, body)
        if u.path == "/custom/run":
            text, goals = body.get("rules"), body.get("goals", [])
            if not isinstance(text, str) or not isinstance(goals, list) or not all(isinstance(g, str) for g in goals):
                self.send_error(400); return
            cc = next((c for c in get_compilers() if c["id"] == body.get("cc")), None) if body.get("cc") else None
            if body.get("cc") and cc is None:
                self.send_error(404); return                      # only compilers that discovery found
            make = plat.make_program()
            chosen = (cc.get("make_command") or cc["command"]) if cc else (plat.make_var(GCC) if GCC else None)
            try:
                tmo = int(body.get("timeout") or rules.DEFAULT_TIMEOUT)
            except (TypeError, ValueError):
                tmo = rules.DEFAULT_TIMEOUT
            ws = WS
            label = str(body.get("label") or "Makefile")[:80]
            self._stream(rules.execute(
                text=text, goals=[g.strip() for g in goals], include=None, make=make, label=label,
                shell=plat.trace_shell(ROOT, make), gcc=chosen, env=cc_env(cc) if cc else None, root=ws.root,
                match=tracer(ws.files()) if ws.root != ROOT.resolve() else tracer(),
                project_targets=({n["id"][5:] for n in build()["nodes"] if n["id"].startswith("make:")}
                                 if ws.root == ROOT.resolve() else set()),
                dry=bool(body.get("dry")), timeout=tmo, lock=RUN_LOCK))
        elif u.path == "/custom/stop":
            self._stream(iter([{"type": "stopped" if rules.stop(str(body.get("id", ""))) else "error",
                                "message": "No such run."}]))
        elif u.path == "/ai/install":
            self._stream(ai.install())
        elif u.path == "/ai/start":
            self._stream(ai.start())
        elif u.path == "/ai/pull":
            self._stream(ai.pull(str(body.get("model", ""))))
        elif u.path == "/ai/ask":
            st = ai.status()
            model = body.get("model") or st["use"]
            q, run = body.get("question", ""), body.get("run")
            if not isinstance(q, str) or not (run is None or isinstance(run, dict)) or (not q.strip() and not run):
                self.send_error(400); return
            if not model or model not in [m["name"] for m in st["models"]]:
                self._stream(iter([{"type": "error", "message": "No usable model is installed."}]))
            else:
                self._stream(ai.ask(q, run or {}, model, web=bool(body.get("web"))))
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            self.send((ROOT / "tools" / "graph.html").read_text(encoding="utf-8").replace("__AI_TOKEN__", TOKEN),
                      "text/html; charset=utf-8")
        elif self.path == "/ai/status":
            self.send(json.dumps(ai.status()), "application/json")
        elif self.path == "/graph.json":
            self.send(json.dumps(build()), "application/json")
        elif self.path.startswith("/compilers.json"):
            q = parse_qs(urlparse(self.path).query)
            self.send(json.dumps(get_compilers(refresh="refresh" in q)), "application/json")
        elif self.path.startswith("/run/"):
            u = urlparse(self.path)
            t, q = u.path[5:], parse_qs(u.query)
            if t not in TARGETS:
                self.send_error(404); return
            cc_id = (q.get("cc") or [None])[0]
            cc = next((c for c in get_compilers() if c["id"] == cc_id), None) if cc_id else None
            if cc_id and cc is None:       # only compilers that discovery found can be run
                self.send_error(404); return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            # SHELL=trace-shell makes make report every recipe line it executes, in order
            chosen = (cc.get("make_command") or cc["command"]) if cc else (plat.make_var(GCC) if GCC else None)
            make = plat.make_program()
            ts = plat.trace_shell(ROOT, make)        # None where it cannot work (Windows without MSYS make)
            cmd = [make, t] + (["SHELL=" + ts] if ts else []) + (["GCC=" + chosen] if chosen else [])
            match = tracer()
            RUN_LOCK.acquire()
            # PYTHONUTF8: a Python run by make would otherwise write ε and ✔ in the Windows code page and crash
            p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                 encoding="utf-8", errors="replace",
                                 env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", **(cc_env(cc) if cc else {})})
            self.wfile.write(("event: start\ndata: %s\n\n" % json.dumps(
                {"compiler": cc["name"] if cc else "default", "command": chosen or "make default", "trace": ts is not None})).encode())
            try:
                for line in p.stdout:
                    line = line.rstrip("\n")
                    if line.startswith(MARK):
                        nodes = match(line[len(MARK):])
                        if nodes:
                            step = {"cmd": line[len(MARK):], "nodes": nodes}
                            self.wfile.write(("event: step\ndata: %s\n\n" % json.dumps(step)).encode()); self.wfile.flush()
                        continue
                    self.wfile.write(("data: %s\n\n" % json.dumps(line)).encode()); self.wfile.flush()
                code = p.wait()
                self.wfile.write(("event: done\ndata: %d\n\n" % code).encode()); self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                p.kill()
            finally:
                RUN_LOCK.release()
        else:
            self.send_error(404)


GCC = find_gcc()
if __name__ == "__main__":
    print("graph: http://localhost:%d   (gcc: %s)" % (PORT, GCC or "none found -- AppleClang will not contract"))
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
