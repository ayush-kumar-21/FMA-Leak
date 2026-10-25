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
import ai, compilers, monitor, plat
from targets import TARGET_INFO
PORT = int(os.environ.get("PORT", 8777))
SKIP = {".git", ".build", "__pycache__", "node_modules"}
TARGETS = list(TARGET_INFO)  # whitelist: exactly the targets described in tools/targets.py
PHASE_OF = {"00": 0, "12": 0, "10": 1, "11": 1, "20": 2, "21": 2, "30": 3, "40": 4, "41": 4, "50": 5, "51": 5,
            "70": 6, "71": 6, "72": 6, "73": 6, "74": 6}   # the docs PLAN.md cites as each phase's evidence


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


def tracer():
    """cmd -> ids of the graph nodes that recipe line touches, matched by file name."""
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
_cc_cache, _cc_lock = None, threading.Lock()
RUN_LOCK = threading.Lock()   # runs share .build/ (the Python tests load libraries from it), so one at a time
HUB = monitor.LiveHub()       # every run's monitor events, for /monitor/live viewers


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


def start_monitor(target, cc, chosen, cmd, ts, tagged):
    """A Monitor for one /run, recording to .monitor/runs/ and publishing to /monitor/live viewers."""
    run_id = monitor.new_run_id(target)
    try:
        rec = monitor.Recorder(run_id)
    except OSError:
        rec = None                                   # a read-only checkout still runs; it just keeps no history

    def sink(ev):
        HUB.publish(ev)
        if rec:
            rec.write(ev)
    return monitor.Monitor(target, compiler=cc["name"] if cc else "default (%s)" % (chosen or "gcc"),
                           command=" ".join(cmd), tagged=tagged if ts else None, sink=sink, run_id=run_id,
                           cc_id=cc["id"] if cc else None)


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, ctype):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(200); self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _local_host(self):
        # blocks DNS-rebinding: the Host header must name this machine ("[::1]:8777" is IPv6 with a port)
        host = (self.headers.get("Host") or "").strip()
        host = host[1:host.find("]")] if host.startswith("[") and "]" in host else host.split(":")[0]
        return host.lower() in ("127.0.0.1", "localhost", "::1")

    def _has_token(self, q):
        """The per-launch token, as ?t= (an EventSource cannot send headers). Only the pages we serve carry it."""
        return secrets.compare_digest((q.get("t") or [""])[0], TOKEN)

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
        if not (u.path.startswith("/ai/") or u.path == "/custom"):
            self.send_error(404); return
        if not self._local_host() or not secrets.compare_digest(self.headers.get("X-FMA-Token", ""), TOKEN):
            self.send_error(403); return
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(min(n, 1 << 20)) or b"{}")
        except ValueError:
            self.send_error(400); return
        if u.path == "/custom":
            self._custom(body)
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

    def _custom(self, body):
        """The user's own settings through the same oracle + checker; events stream as NDJSON."""
        cc_id = body.get("cc")
        cc = next((c for c in get_compilers() if c["id"] == cc_id), None) if cc_id else None
        if cc_id and cc is None:       # only compilers that discovery found can be run
            self.send_error(404); return
        chosen = (cc.get("make_command") or cc["command"]) if cc else (plat.make_var(GCC) if GCC else None)
        cmd = [sys.executable, str(ROOT / "tools" / "custom.py"), "--make", plat.make_program()] + (["--gcc", chosen] if chosen else [])

        def events():
            with RUN_LOCK:             # builds share the compiler and CPU with `make` runs
                p = subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, encoding="utf-8", errors="replace",
                                     env={**os.environ, "PYTHONUTF8": "1", **(cc_env(cc) if cc else {})})
                killer = threading.Timer(900, p.kill); killer.start()
                try:
                    p.stdin.write(json.dumps({k: v for k, v in body.items() if k != "cc"})); p.stdin.close()
                    yield {"type": "start", "compiler": cc["name"] if cc else "default", "command": chosen or "make default"}
                    said = False
                    for line in p.stdout:
                        try:
                            ev = json.loads(line)
                        except ValueError:
                            ev = {"type": "log", "text": line.rstrip()}
                        said = said or ev.get("type") == "error"
                        yield ev
                    if p.wait() != 0 and not said:
                        yield {"type": "error", "message": "the custom run exited with status %s" % p.returncode}
                finally:
                    killer.cancel(); p.kill()
        self._stream(events())

    def do_GET(self):
        # Any page open in the browser can make a GET to localhost, and after DNS rebinding read the reply. The
        # Host check stops the reading; the token (below) stops other pages starting make, the compiler or a
        # built library at all.
        if not self._local_host():
            self.send_error(403); return
        if urlparse(self.path).path in ("/", "/index.html"):   # a query string (?dim=2) still serves the page
            self.send((ROOT / "tools" / "graph.html").read_text(encoding="utf-8").replace("__AI_TOKEN__", TOKEN),
                      "text/html; charset=utf-8")
        elif self.path == "/ai/status":
            self.send(json.dumps(ai.status()), "application/json")
        elif self.path == "/targets.json":
            self.send(json.dumps([{"id": k, **v} for k, v in TARGET_INFO.items()]), "application/json")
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
            if not self._has_token(q):
                self.send_error(403); return
            cc_id = (q.get("cc") or [None])[0]
            cc = next((c for c in get_compilers() if c["id"] == cc_id), None) if cc_id else None
            if cc_id and cc is None:       # only compilers that discovery found can be run
                self.send_error(404); return
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            # SHELL=trace-shell makes make report every recipe line it executes, in order, tagged with its target
            chosen = (cc.get("make_command") or cc["command"]) if cc else (plat.make_var(GCC) if GCC else None)
            make = plat.make_program()
            ts = plat.trace_shell(ROOT, make)        # None where it cannot work (Windows without MSYS make)
            tagged = bool(ts) and monitor.make_tags_targets(make)
            overrides = ["GCC=" + chosen] if chosen else []
            cmd = monitor.make_command(make, t, ts, tagged, overrides)
            match = tracer()
            # PYTHONUTF8: a Python run by make would otherwise write ε and ✔ in the Windows code page and crash
            env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", **(cc_env(cc) if cc else {})}
            RUN_LOCK.acquire()
            p, mon = None, None
            try:
                mon = start_monitor(t, cc, chosen, cmd, ts, tagged)
                mon.start(monitor.make_vars(make, ROOT, overrides, env=env))
                p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     encoding="utf-8", errors="replace", env=env)
                self.wfile.write(("event: start\ndata: %s\n\n" % json.dumps(
                    {"compiler": cc["name"] if cc else "default", "command": chosen or "make default", "trace": ts is not None,
                     "run": mon.run_id})).encode())
                for line in p.stdout:
                    for ev in mon.feed(line):
                        if ev["type"] == "line":
                            self.wfile.write(("data: %s\n\n" % json.dumps(ev["text"])).encode()); self.wfile.flush()
                        elif ev["type"] == "begin" and ev["kind"] == "recipe":
                            nodes = match(ev["cmd"])
                            if nodes:
                                step = {"cmd": ev["cmd"], "nodes": nodes}
                                self.wfile.write(("event: step\ndata: %s\n\n" % json.dumps(step)).encode()); self.wfile.flush()
                code = p.wait()
                self.wfile.write(("event: done\ndata: %d\n\n" % code).encode()); self.wfile.flush()
                # still holding RUN_LOCK: probes load the libraries this run built, which no build may overwrite meanwhile
                try:
                    mon.after_run(make, env)
                finally:
                    mon.finish(code)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                if p:
                    p.kill()
            finally:
                if mon and not mon.done:
                    mon.finish(None)
                RUN_LOCK.release()
        elif urlparse(self.path).path.startswith("/monitor"):
            self._monitor(urlparse(self.path))
        else:
            self.send_error(404)

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def _monitor(self, u):
        """The execution monitor page and its data. Read-only, except /monitor/codegen and /monitor/probe, which run
        the compiler and the built libraries exactly as a recorded step or `make` would."""
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        path = u.path.rstrip("/") or "/monitor"
        if path in ("/monitor/codegen", "/monitor/probe") and not self._has_token(parse_qs(u.query)):
            self.send_error(403); return
        if path == "/monitor":
            self.send((ROOT / "tools" / "monitor.html").read_text(encoding="utf-8").replace("__AI_TOKEN__", TOKEN),
                      "text/html; charset=utf-8")
        elif path == "/monitor/live":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream"); self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            try:
                for ev in HUB.follow():
                    self.wfile.write(b": keepalive\n\n" if ev is None else ("data: %s\n\n" % json.dumps(ev)).encode())
                    self.wfile.flush()
            except OSError:          # the viewer went away
                pass
        elif path == "/monitor/runs":
            self._json(monitor.list_runs())
        elif path == "/monitor/run":
            try:
                self._json(monitor.load_run(q.get("id", "")))
            except (ValueError, OSError):
                self._json({"error": "no such run"}, 404)
        elif path in ("/monitor/codegen", "/monitor/symbols"):
            try:
                evs = monitor.load_run(q.get("run", ""))
                b = monitor.find_step(evs, int(q.get("step", "")))
            except (ValueError, OSError, KeyError):
                self._json({"error": "no such run or step"}, 404); return
            if path == "/monitor/symbols":
                self._json(monitor.step_symbols(b)); return
            run = evs[0] if evs and evs[0].get("type") == "run" else {}
            cc = next((c for c in get_compilers() if c["id"] == run.get("cc_id")), None) if run.get("cc_id") else None
            self._json(monitor.codegen(b["cmd"], monitor.step_cwd(b), q.get("fn") or None,
                                       env={**os.environ, **(cc_env(cc) if cc else {})}))
        elif path == "/monitor/values":
            try:
                f, B, lam = float(q.get("f", 1)), float(q.get("B", 1000)), float(q.get("lam", 10))
                S, U, seed = int(q.get("S", 1)), float(q.get("U", 0.4)), int(q.get("seed", 1))
            except ValueError:
                self._json({"error": "every field needs a number"}, 400); return
            found = None
            if q.get("find"):
                us, tries = monitor.find_witnesses(f, B, lam, S, n=1, seed=seed) if not monitor.validate(f, B, lam, S, 0.5) else ([], 0)
                if not us:
                    self._json({"error": "no draw in %d tries changes the pre-snap value (with lambda a power of two and S = +-1, "
                                         "sl*L is exact and contraction cannot change anything)" % tries}); return
                U, found = us[0], {"draw": tries, "seed": seed}
            r = monitor.walk(f, B, lam, S, U)
            r["found"] = found
            self._json(r)
        elif path == "/monitor/probe":
            try:
                params = {"f": float(q.get("f", 1)), "B": float(q.get("B", 1000)), "lam": float(q.get("lam", 10)), "S": int(q.get("S", 1))}
            except ValueError:
                self._json({"error": "every field needs a number"}, 400); return
            if monitor.validate(params["f"], params["B"], params["lam"], params["S"], 0.5):
                self._json({"error": monitor.validate(params["f"], params["B"], params["lam"], params["S"], 0.5)}, 400); return
            if not RUN_LOCK.acquire(timeout=2):      # a build may be rewriting these libraries right now
                self._json({"error": "a run is in progress; probe again when it finishes"}, 409); return
            try:
                libs = monitor.snapping_libraries()
                self._json(monitor.run_probe(libs, **params) if libs else {"error": "no libraries in .build yet: run make lib or make oracle", "libs": []})
            finally:
                RUN_LOCK.release()
        else:
            self.send_error(404)


GCC = find_gcc()
if __name__ == "__main__":
    print("graph: http://localhost:%d   (gcc: %s)" % (PORT, GCC or "none found -- AppleClang will not contract"))
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
