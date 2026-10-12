"""Run Makefile rules the user wrote in the editor, and report the path through them.

    parse_graph(text)      the rules and what each depends on, for the diagram
    inject(text)           the same text with a marker as the first recipe line of every rule
    execute(...)           run it and yield events: start, target, step, out, diag, done | error
    stop(run_id)           kill a run (and everything it started)

How the path is found. GNU make does not say which rule a recipe line belongs to (and macOS ships make 3.81, which
has no --trace). So every rule gets one extra first recipe line, `@echo @@FMA_TARGET@@ $@`, which names the rule
that is about to run. `$@` is the real target, so pattern rules and rules named by variables work too. The extra
lines shift line numbers; `inject` returns a map and make's messages ("rules:12: *** missing separator") are
rewritten back to the numbers in the editor. The recipe lines themselves are reported by tools/trace-shell.

These are the user's own commands, run as the user, in the project folder. Nothing here sandboxes them; what it does
is bound them (time limit, output cap, a Stop that kills the whole process tree) and refuse to run unless the caller
has already authenticated the request (tools/graph.py does that).
"""
import os
import re
import signal
import subprocess
import tempfile
import threading
import time
import secrets
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import plat  # noqa: E402

MARK = "@@FMA_TARGET@@"
READY = "@@FMA_READY@@"
MAX_TEXT = 256 * 1024
MAX_OUTPUT = 2 * 1024 * 1024
DEFAULT_TIMEOUT, MAX_TIMEOUT = 120, 600

_RULE = re.compile(r"^([^\s#:=\t\\][^:=#]*?)\s*:(?![:=])\s*(.*)$")
_ASSIGN_RHS = re.compile(r"^\s*[\w.]+\s*[:+?!]?=")
_SPECIAL = re.compile(r"^\.[A-Z_]+$")
_GOAL_OK = re.compile(r"^[A-Za-z0-9_./%+-]+$")


def _rule_line(line):
    """(targets, rest) if this line starts a rule, else None. Variable assignments and special targets are not rules."""
    m = _RULE.match(line)
    if not m or _ASSIGN_RHS.match(m.group(2)):
        return None
    targets = m.group(1).split()
    if not targets or all(_SPECIAL.match(t) for t in targets):
        return None
    return targets, m.group(2)


# ---------------------------------------------------------------- the diagram
def parse_graph(text, project_targets=()):
    """Nodes and edges for the diagram, and the default goal (the first ordinary rule, as make would pick).

    kind: rule = defined in the editor, project = a target of the project's own Makefile, file = anything else.
    Targets and prerequisites that contain `$` or `%` cannot be named without running make, so they are left out
    here; they appear on the diagram when they actually run."""
    lines = text.split("\n")
    nodes, edges, order = {}, [], []
    i = 0
    while i < len(lines):
        line = lines[i]
        r = _rule_line(line) if not line.startswith("\t") else None
        i += 1
        if not r:
            continue
        targets, rest = r
        while rest.rstrip().endswith("\\") and i < len(lines):          # a prerequisite list continued on the next line
            rest = rest.rstrip()[:-1] + " " + lines[i].strip()
            i += 1
        rest = rest.split(";", 1)[0].split("#", 1)[0]
        deps = [d for d in rest.replace("|", " ").split() if not set(d) & set("$%")]
        for t in targets:
            if set(t) & set("$%"):
                continue
            nodes.setdefault(t, {"id": t, "label": t, "kind": "rule"})
            order.append(t)
            for d in deps:
                edges.append({"from": d, "to": t})
    for e in edges:
        if e["from"] not in nodes:
            nodes[e["from"]] = {"id": e["from"], "label": e["from"],
                                "kind": "project" if e["from"] in project_targets else "file"}
    return {"nodes": list(nodes.values()), "edges": edges, "goal": order[0] if order else None}


# ---------------------------------------------------------------- markers
def inject(text, include=None, ready=True):
    """(generated makefile, omap): omap[g-1] is the editor line that generated line g. `include` is the path of a
    makefile to include after the rules (the marked copy of the project's own Makefile).

    A marker is inserted before the first recipe line of each rule. An inline recipe (`a: b ; cmd`) is moved onto its
    own line so it can be marked too. A rule with no recipe gets no marker, which is correct: nothing runs."""
    lines = text.split("\n")
    out, omap = [], []
    need = cont = False

    def emit(s, src):
        out.append(s)
        omap.append(src)

    for n, line in enumerate(lines, 1):
        if cont:
            emit(line, n)
            cont = line.rstrip().endswith("\\")
            continue
        if line.startswith("\t"):
            if need:
                emit("\t@echo %s $@" % MARK, n)
                need = False
            emit(line, n)
            cont = line.rstrip().endswith("\\")
            continue
        r = _rule_line(line)
        if r:
            semi = line.find(";") if "$(" not in line.split(";", 1)[0] else -1
            if semi >= 0 and not line.rstrip().endswith("\\"):
                emit(line[:semi].rstrip(), n)
                emit("\t@echo %s $@" % MARK, n)
                emit("\t" + line[semi + 1:].strip(), n)
                need = False
            else:
                emit(line, n)
                need = True
                cont = line.rstrip().endswith("\\")
            continue
        emit(line, n)
        cont = line.rstrip().endswith("\\")
        if line.strip() and not line.lstrip().startswith("#"):
            need = False                                # a non-rule line ends the rule's recipe
    if include:
        emit("", len(lines))
        emit("include " + include, len(lines))
    if ready:
        # Evaluated when make reaches this line, i.e. after everything above has been parsed. Commands that make runs
        # before it ($(shell uname -s) in the project Makefile, say) are not recipe lines and are not reported as steps.
        emit("__fma_ready := $(shell echo %s)" % READY, len(lines))
    return "\n".join(out) + "\n", omap


def check_goals(goals):
    """Goals become make's arguments (no shell is involved), but a goal like `-f` or `VAR=x` would change what make
    does, so only plain target names are accepted."""
    bad = [g for g in goals if not _GOAL_OK.match(g) or g.startswith("-")]
    return bad


# ---------------------------------------------------------------- running
_RUNS, _RUNS_LOCK = {}, threading.Lock()


def _popen_kwargs():
    if plat.is_windows():
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)}
    return {"start_new_session": True}


def _kill(p):
    try:
        if plat.is_windows():
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=10)
        else:
            os.killpg(p.pid, signal.SIGKILL)
    except Exception:
        try:
            p.kill()
        except Exception:
            pass


def sweep(folder, older_than=3600):
    """Remove generated makefiles left by a run that was killed before it could clean up (the server was stopped,
    or the machine slept). Only files this module names, and only old ones, so a run in progress is never touched."""
    now = time.time()
    for f in Path(folder).glob("run-*.mk"):
        try:
            if now - f.stat().st_mtime > older_than:
                f.unlink()
        except OSError:
            pass


def stop(run_id):
    with _RUNS_LOCK:
        run = _RUNS.get(run_id)
    if not run:
        return False
    run["why"] = run["why"] or "stopped"
    _kill(run["p"])
    return True


def work_dir():
    """Where generated makefiles live: the system temp folder, so a user's own project is never given a .build/ or a
    stray file. They are deleted after each run."""
    d = Path(tempfile.gettempdir()) / "fma-rules"
    d.mkdir(parents=True, exist_ok=True)
    return d


def execute(*, text, goals, include=None, make="make", shell=None, gcc=None, env=None, root, match=lambda c: [],
            project_targets=(), dry=False, timeout=DEFAULT_TIMEOUT, lock=None, label="rules"):
    """Yield events for one run. The caller has authenticated the request.

    `root` is the directory the commands run in (the user's workspace); `text` is the makefile to run; `include` is
    an optional path of another makefile to include (its rules are marked too); `label` is the name shown in error
    messages ("Makefile:4: *** missing separator").

    Events: start {id, graph, goals, dry} | target {name, n} | step {cmd, nodes, target} | out {text} |
            diag {line, text} | done {code, secs, reason} | error {message}."""
    root = Path(root)
    if len(text) > MAX_TEXT:
        yield {"type": "error", "message": "The rules are larger than %d KB." % (MAX_TEXT // 1024)}
        return
    graph = parse_graph(text, project_targets)
    goals = [g for g in goals if g]
    bad = check_goals(goals)
    if bad:
        yield {"type": "error", "message": "Not a plain target name: %s" % ", ".join(bad)}
        return
    if not goals and not graph["goal"]:
        yield {"type": "error", "message": "There are no rules to run. Write a rule such as `hello:` followed by a Tab and a command."}
        return
    if lock is not None and not lock.acquire(blocking=False):
        yield {"type": "error", "message": "Another run is using the build folder. Try again in a moment."}
        return
    run_id = secrets.token_hex(6)
    wd = work_dir()
    mk, pj = wd / ("run-%s.mk" % run_id), wd / ("run-%s-included.mk" % run_id)
    mk_rel, pj_rel = plat.make_var(mk), plat.make_var(pj)
    gen, omap = inject(text, include=pj_rel if include else None)
    pomap = []
    try:
        sweep(wd)
        mk.write_text(gen, encoding="utf-8", newline="\n")
        if include:
            # An included makefile gets markers too, so its rules show up in the path as themselves.
            pgen, pomap = inject((root / include).read_text(encoding="utf-8"), ready=False)
            pj.write_text(pgen, encoding="utf-8", newline="\n")
        cmd = [make, "-f", mk_rel] + (["-n"] if dry else []) + (["SHELL=" + shell] if shell and not dry else []) \
            + (["GCC=" + gcc] if gcc else []) + goals
        penv = {k: v for k, v in os.environ.items() if k not in ("MAKEFLAGS", "MAKELEVEL", "MFLAGS")}
        penv.update(env or {})
        penv.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        yield {"type": "start", "id": run_id, "graph": graph, "goals": goals or [graph["goal"]], "dry": dry,
               "traced": bool(shell) and not dry}
        t0 = time.monotonic()
        p = subprocess.Popen(cmd, cwd=str(root), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace", env=penv, **_popen_kwargs())
        run = {"p": p, "why": None}
        with _RUNS_LOCK:
            _RUNS[run_id] = run
        timer = threading.Timer(max(5, min(int(timeout), MAX_TIMEOUT)), lambda: (run.__setitem__("why", run["why"] or "timeout"), _kill(p)))
        timer.daemon = True
        timer.start()
        cur, n, size = None, 0, 0
        ready = not (shell and not dry)             # with the step trace, wait for the READY line
        loc = re.compile(re.escape(mk_rel) + r":(\d+):")
        ploc = re.compile(re.escape(pj_rel) + r":(\d+):")
        marker = re.compile(re.escape(MARK) + r" (\S+)")

        def back(m):
            g = int(m.group(1))
            return "%s:%d:" % (label, omap[g - 1] if 1 <= g <= len(omap) else g)

        def pback(m):
            g = int(m.group(1))
            return "%s:%d:" % (include, pomap[g - 1] if 1 <= g <= len(pomap) else g)
        try:
            for raw in p.stdout:
                line = raw.rstrip("\n").rstrip("\r")
                size += len(line) + 1
                if size > MAX_OUTPUT:
                    run["why"] = run["why"] or "output limit"
                    _kill(p)
                    break
                if line.startswith("@@TRACE@@ "):
                    c = line[len("@@TRACE@@ "):]
                    if READY in c:
                        ready = True
                        continue
                    if MARK in c or not ready:
                        continue                                  # our marker line (reported as a target below), or parse-time
                    yield {"type": "step", "cmd": c, "nodes": match(c), "target": cur}
                    continue
                m = marker.search(line)
                if m and (line.startswith(MARK) or line.lstrip().startswith("echo " + MARK)):
                    n += 1
                    cur = m.group(1)
                    yield {"type": "target", "name": cur, "n": n}
                    continue
                line = ploc.sub(pback, loc.sub(back, line))
                if dry and cur is not None and not line.startswith("make:") and not line.startswith(label + ":"):
                    yield {"type": "step", "cmd": line, "nodes": match(line), "target": cur}
                d = re.match(r"^" + re.escape(label) + r":(\d+): (.*)$", line)
                if d:
                    yield {"type": "diag", "line": int(d.group(1)), "text": d.group(2)}
                yield {"type": "out", "text": line}
        finally:
            timer.cancel()
            code = p.wait()
            p.stdout.close()
        yield {"type": "done", "code": code, "secs": round(time.monotonic() - t0, 2), "reason": run["why"]}
    except OSError as e:
        yield {"type": "error", "message": "Could not start make: %s" % e}
    finally:
        with _RUNS_LOCK:
            _RUNS.pop(run_id, None)
        for f in (mk, pj):
            try:
                f.unlink()
            except OSError:
                pass
        if lock is not None:
            lock.release()
