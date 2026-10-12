"""The editor's view of the file system: a workspace (a folder), and safe operations inside it.

    Workspace(root).list / read / write / create / rename / delete / files
    browse(path)         list the folders at ANY path, so the user can pick a workspace (names only, never contents)
    new_project(...)     create a folder from a template
    recents              remembered workspaces

The page can read and write files on this computer, so the rule is simple and enforced in one place: every path a
request names is resolved (symlinks followed) and must land inside the workspace root, or the request is refused.
"..", absolute paths, drive letters, NUL bytes and symlinks that point outside are all refused before any file is
touched. The server (tools/graph.py) additionally requires the per-launch token and a localhost Host header.
"""
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

#: Folders that are noise in a project tree. They are hidden from the explorer, not forbidden.
IGNORE = {".git", ".build", "__pycache__", "node_modules", ".fma-trash", ".venv", "venv", ".idea", ".vscode", ".DS_Store"}
MAX_FILE = 2 * 1024 * 1024
MAX_ENTRIES = 3000
MAX_FILES = 5000
NAME_BAD = re.compile(r'[\x00-\x1f<>:"/\\|?*]')
WINDOWS_RESERVED = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)(\..*)?$", re.I)


class WorkspaceError(Exception):
    """`status` is the HTTP status the server should answer with."""

    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def _norm(p):
    return os.path.normcase(os.path.abspath(str(p)))


def within(path, root):
    a, b = _norm(path), _norm(root)
    try:
        return os.path.commonpath([a, b]) == b
    except ValueError:                                  # different drives on Windows
        return False


def _valid_name(name):
    if not isinstance(name, str) or not name.strip() or name in (".", "..") or NAME_BAD.search(name):
        raise WorkspaceError(400, "That name cannot be used: %r. Avoid slashes and the characters < > : \" | ? *." % (name,))
    if len(name) > 200 or name != name.strip() or name.endswith("."):
        raise WorkspaceError(400, "That name cannot be used: %r." % (name,))
    if WINDOWS_RESERVED.match(name):
        raise WorkspaceError(400, "%r is a reserved name on Windows." % name)
    return name


class Workspace:
    def __init__(self, root):
        r = Path(root).expanduser()
        if not r.is_dir():
            raise WorkspaceError(404, "That folder does not exist: %s" % root)
        self.root = r.resolve()
        if self.root == Path(self.root.anchor):
            raise WorkspaceError(400, "Choose a folder, not the root of a drive.")
        self.name = self.root.name or str(self.root)

    # ------------------------------------------------------------ paths
    def safe(self, rel, *, exists=True, follow=True):
        """The absolute path for `rel`, or WorkspaceError. With follow=False a final symlink is not followed (so a
        link can be renamed or removed without touching what it points at)."""
        if not isinstance(rel, str) or "\x00" in rel:
            raise WorkspaceError(400, "Not a valid path.")
        rel = rel.replace("\\", "/")
        if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
            raise WorkspaceError(403, "Paths must be relative to the workspace.")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if ".." in parts:
            raise WorkspaceError(403, "A path may not contain '..'.")
        p = self.root.joinpath(*parts) if parts else self.root
        if follow or not parts:
            target = p.resolve()
        else:
            target = p.parent.resolve() / p.name                 # resolve everything except the last component
        if not within(target, self.root):
            raise WorkspaceError(403, "That path is outside the workspace.")
        if exists and not os.path.lexists(target if not follow else p):
            raise WorkspaceError(404, "No such file or folder: %s" % rel)
        return target

    def rel(self, p):
        r = os.path.relpath(str(p), str(self.root)).replace(os.sep, "/")
        return "" if r == "." else r

    # ------------------------------------------------------------ listing
    def list(self, rel=""):
        d = self.safe(rel)
        if not d.is_dir():
            raise WorkspaceError(400, "Not a folder: %s" % rel)
        out = []
        try:
            names = sorted(os.listdir(d), key=lambda n: n.lower())
        except OSError as e:
            raise WorkspaceError(403, "Cannot read that folder: %s" % e.strerror)
        for n in names:
            if n in IGNORE:
                continue
            p = d / n
            try:
                st = p.lstat()
                is_link = p.is_symlink()
                real_ok = within(p.resolve(), self.root) if is_link else True
                is_dir = p.is_dir() if real_ok else False
            except OSError:
                continue
            out.append({"name": n, "type": "dir" if is_dir else "file", "size": 0 if is_dir else st.st_size,
                        "link": is_link, "outside": is_link and not real_ok})
            if len(out) >= MAX_ENTRIES:
                break
        out.sort(key=lambda e: (e["type"] != "dir", e["name"].lower()))
        return out

    def files(self, limit=MAX_FILES, seconds=1.5):
        """Relative paths of the workspace's files (ignoring noise folders), for matching commands to files. Bounded in
        count and in time, so opening a huge folder (a home directory) cannot stall a run."""
        out, stop = [], time.monotonic() + seconds
        for dp, dn, fn in os.walk(self.root):
            if time.monotonic() > stop:
                break
            dn[:] = sorted(d for d in dn if d not in IGNORE and not os.path.islink(os.path.join(dp, d)))
            for f in sorted(fn):
                out.append(self.rel(Path(dp) / f))
                if len(out) >= limit:
                    return out
        return out

    # ------------------------------------------------------------ files
    def read(self, rel):
        p = self.safe(rel)
        if not p.is_file():
            raise WorkspaceError(400, "Not a file: %s" % rel)
        size = p.stat().st_size
        if size > MAX_FILE:
            raise WorkspaceError(413, "This file is %.1f MB; the editor opens files up to %d MB." % (size / 1e6, MAX_FILE // (1024 * 1024)))
        raw = p.read_bytes()
        if b"\x00" in raw[:8192]:
            raise WorkspaceError(415, "This looks like a binary file, so it is not opened in the text editor.")
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise WorkspaceError(415, "This file is not valid UTF-8 text, so it is not opened (saving would corrupt it).")
        bom = text.startswith("﻿")
        if bom:
            text = text[1:]
        crlf = "\r\n" in text
        # mtime is a STRING: nanoseconds are ~1.8e18, above 2**53, so a JSON number would be rounded by JavaScript and
        # the round trip would report a conflict on every save.
        # The editor works on \n. The original line ending is returned so a save puts it back instead of silently
        # rewriting a whole file's line endings.
        return {"path": self.rel(p), "content": text.replace("\r\n", "\n"), "eol": "crlf" if crlf else "lf", "bom": bom,
                "mtime": str(p.stat().st_mtime_ns), "size": size}

    def write(self, rel, content, eol="lf", mtime=None, force=False, bom=False):
        if not isinstance(content, str):
            raise WorkspaceError(400, "Content must be text.")
        p = self.safe(rel, exists=False)
        if p.exists() and not p.is_file():
            raise WorkspaceError(400, "Not a file: %s" % rel)
        if not p.parent.is_dir():
            raise WorkspaceError(404, "The folder does not exist: %s" % self.rel(p.parent))
        data = content.replace("\r\n", "\n")
        if eol == "crlf":
            data = data.replace("\n", "\r\n")
        raw = (("﻿" if bom else "") + data).encode("utf-8")
        if len(raw) > MAX_FILE:
            raise WorkspaceError(413, "That is larger than %d MB." % (MAX_FILE // (1024 * 1024)))
        if p.exists() and mtime is not None and not force and p.stat().st_mtime_ns != int(mtime):
            raise WorkspaceError(409, "This file changed on disk since you opened it.")
        mode = p.stat().st_mode if p.exists() else None
        fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".fma-save-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            if mode is not None:
                os.chmod(tmp, mode)                       # keep the executable bit and the rest
            os.replace(tmp, p)                            # atomic: a crash never leaves a half-written file
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return {"path": self.rel(p), "mtime": str(p.stat().st_mtime_ns), "size": len(raw)}

    def create(self, rel, kind):
        if kind not in ("file", "dir"):
            raise WorkspaceError(400, "Create a file or a dir.")
        p = self.safe(rel, exists=False)
        _valid_name(p.name)
        if os.path.lexists(p):
            raise WorkspaceError(409, "%s already exists." % p.name)
        if not p.parent.is_dir():
            raise WorkspaceError(404, "The folder does not exist: %s" % self.rel(p.parent))
        if kind == "dir":
            p.mkdir()
        else:
            p.touch()
        return {"path": self.rel(p)}

    def rename(self, rel, to):
        src = self.safe(rel, follow=False)
        if src == self.root:
            raise WorkspaceError(400, "The workspace folder itself cannot be renamed here.")
        dst = self.safe(to, exists=False, follow=False)
        _valid_name(dst.name)
        if os.path.lexists(dst):
            raise WorkspaceError(409, "%s already exists." % dst.name)
        if not dst.parent.is_dir():
            raise WorkspaceError(404, "The destination folder does not exist.")
        if src.is_dir() and within(dst, src):
            raise WorkspaceError(400, "A folder cannot be moved into itself.")
        os.rename(src, dst)
        return {"path": self.rel(dst)}

    def delete(self, rel):
        """Deleting moves the item to <workspace>/.fma-trash/<time>/ so it can be recovered. Nothing is erased."""
        src = self.safe(rel, follow=False)
        if src == self.root:
            raise WorkspaceError(400, "The workspace folder itself cannot be deleted here.")
        stamp = time.strftime("%Y%m%d-%H%M%S")
        dst = self.root / ".fma-trash" / stamp / self.rel(src)
        n = 1
        while os.path.lexists(dst):
            n += 1
            dst = self.root / ".fma-trash" / ("%s-%d" % (stamp, n)) / self.rel(src)
        dst.parent.mkdir(parents=True, exist_ok=True)
        os.rename(src, dst)
        return {"trash": self.rel(dst)}


# ---------------------------------------------------------------- choosing a workspace
def browse(path=None, hidden=False):
    """Folders at `path` (default: the home folder). Names only: this is for picking a workspace, so it never
    returns file contents, and files are not listed."""
    start = Path(path).expanduser() if path else Path.home()
    try:
        d = start.resolve()
    except OSError as e:
        raise WorkspaceError(404, "Cannot open %s: %s" % (path, e))
    if not d.is_dir():
        raise WorkspaceError(404, "That is not a folder: %s" % path)
    dirs = []
    try:
        names = sorted(os.listdir(d), key=lambda n: n.lower())
    except OSError as e:
        raise WorkspaceError(403, "Cannot read that folder: %s" % (e.strerror or e))
    for n in names:
        if (n.startswith(".") and not hidden) or n in IGNORE and n != ".git":
            continue
        p = d / n
        try:
            if not p.is_dir():
                continue
            has_make = (p / "Makefile").is_file() or (p / "GNUmakefile").is_file() or (p / "makefile").is_file()
            dirs.append({"name": n, "project": has_make or (p / ".git").exists(), "makefile": has_make})
        except OSError:
            continue
        if len(dirs) >= MAX_ENTRIES:
            break
    parent = d.parent if d.parent != d else None
    roots = []
    if os.name == "nt":
        import string
        roots = [l + ":\\" for l in string.ascii_uppercase if os.path.exists(l + ":\\")]
    return {"path": str(d), "parent": str(parent) if parent else None, "home": str(Path.home()), "roots": roots,
            "dirs": dirs, "sep": os.sep, "isWorkspaceCandidate": d != Path(d.anchor),
            "makefile": any((d / n).is_file() for n in ("Makefile", "GNUmakefile", "makefile"))}


TEMPLATES = {
    "rules": {"label": "Make rules", "about": "A Makefile with a few rules that depend on each other, to see the path.",
              "files": {"Makefile": """# Rules run in dependency order. Commands under a rule start with a Tab.
all: report

greet:
\t@echo "hello from greet"

build: greet
\t@echo "building"

report: build
\t@echo "done"

.PHONY: all greet build report
"""}},
    "c": {"label": "C program", "about": "hello.c and a Makefile that builds, runs and cleans it with $(CC).",
          "files": {"hello.c": '#include <stdio.h>\n\nint main(void) {\n    printf("hello, world\\n");\n    return 0;\n}\n',
                    "Makefile": """CC ?= cc
CFLAGS ?= -O2 -Wall

build: hello

hello: hello.c
\t$(CC) $(CFLAGS) hello.c -o hello

run: hello
\t./hello

clean:
\trm -f hello

.PHONY: build run clean
"""}},
    "empty": {"label": "Empty folder", "about": "Just a folder. Add files from the explorer.", "files": {}},
}


def new_project(parent, name, template):
    if template not in TEMPLATES:
        raise WorkspaceError(400, "Unknown template.")
    _valid_name(name)
    par = Path(parent).expanduser()
    if not par.is_dir():
        raise WorkspaceError(404, "The location does not exist: %s" % parent)
    dest = par.resolve() / name
    if dest.exists() and any(dest.iterdir()):
        raise WorkspaceError(409, "%s already exists and is not empty." % dest)
    dest.mkdir(exist_ok=True)
    for fname, body in TEMPLATES[template]["files"].items():
        (dest / fname).write_text(body, encoding="utf-8", newline="\n")
    return str(dest)


# ---------------------------------------------------------------- remembered workspaces
def config_path():
    return Path(os.environ.get("FMA_CONFIG") or (Path.home() / ".fma-leak" / "workspaces.json"))


def recents():
    try:
        data = json.loads(config_path().read_text(encoding="utf-8"))
        return [r for r in data.get("recent", []) if isinstance(r, dict) and Path(r.get("path", "")).is_dir()][:12]
    except (OSError, ValueError):
        return []


def remember(path):
    p = str(Path(path).resolve())
    items = [r for r in recents() if r["path"] != p]
    items.insert(0, {"path": p, "name": Path(p).name or p, "opened": int(time.time())})
    try:
        cfg = config_path()
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(json.dumps({"recent": items[:12]}, indent=1), encoding="utf-8")
    except OSError:
        pass                                              # not being able to remember is not an error
    return items[:12]
