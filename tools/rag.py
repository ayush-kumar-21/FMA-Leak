"""Retrieval and answer-checking for the local AI. No model in here: everything is deterministic,
so it can be tested without Ollama.

  Index(chunks).search(q)        BM25 over the project's own docs and code (+ optional web pages)
  load_project() / load_web()    where the chunks come from
  abstain(hits)                  True when nothing retrieved is relevant enough to answer from
  verify(answer, sources)        did the answer stay inside its sources?

Why this exists: a 7B model asked about this project will invent plausible numbers, because the
project's results are not in its training data. We do not try to train that away. We retrieve the
passages that hold the answer, make the model cite them, refuse when there are none, and then
check the answer mechanically (every number and citation must exist in the sources).
"""
import html.parser, json, math, os, re, time, urllib.error, urllib.parse, urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

STOP = set("""a an the and or but if then than that this these those of to in on at by for with from as is are was were be been
being it its it's we our you your i he she they them their what which who whom whose how why when where do does did done can could
should would will shall may might must not no nor so such there here about into over under between also very just only more most
some any each other than too s t""".split())


def tokens(text):
    """Lowercase word tokens; identifiers like ln_cr also contribute their parts; light plural stemming."""
    out = []
    for w in re.findall(r"[a-z0-9]+(?:_[a-z0-9]+)*", text.lower()):
        parts = w.split("_") if "_" in w else []
        for t in [w] + parts:
            if t in STOP or len(t) < 2:
                continue
            if len(t) > 4 and t.endswith("ies"):
                t = t[:-3] + "y"
            elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
                t = t[:-1]
            out.append(t)
    return out


# ---------------------------------------------------------------- chunks
class Chunk:
    __slots__ = ("id", "where", "text", "url", "origin", "toks")

    def __init__(self, where, text, url=None, origin="project"):
        self.where, self.text, self.url, self.origin = where, text.strip(), url, origin
        self.id = None
        # the heading counts twice: a section named "Cost" should win for questions about cost
        self.toks = tokens(where + " " + where + " " + self.text)


def _split_long(text, limit=1400):
    if len(text) <= limit:
        return [text]
    out, cur = [], ""
    for para in re.split(r"\n\s*\n", text):
        if cur and len(cur) + len(para) > limit:
            out.append(cur)
            cur = ""
        cur += ("\n\n" if cur else "") + para
        while len(cur) > limit * 1.5:               # one enormous paragraph: cut on a line break
            cut = cur.rfind("\n", 0, limit) or limit
            out.append(cur[:cut])
            cur = cur[cut:].lstrip()
    if cur.strip():
        out.append(cur)
    return out


def chunk_markdown(path, text, origin="project", url=None):
    out, stack, buf = [], [], []

    def flush():
        body = "\n".join(buf).strip()
        if len(body) > 20:
            label = " › ".join([path] + [h for _, h in stack])
            for i, piece in enumerate(_split_long(body)):
                out.append(Chunk(label + (" (cont.)" if i else ""), piece, url, origin))
        buf.clear()

    in_code = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        m = None if in_code else re.match(r"^(#{1,4})\s+(.*)", line)
        if m:
            flush()
            lvl = len(m.group(1))
            stack[:] = [(l, h) for l, h in stack if l < lvl] + [(lvl, m.group(2).strip())]
        else:
            buf.append(line)
    flush()
    return out


def chunk_code(path, text):
    """Blocks of source separated by blank lines, merged until ~900 characters, so a comment stays with
    the code it explains."""
    out, cur, n = [], [], 0
    blocks = re.split(r"\n\s*\n", text)
    for b in blocks:
        if cur and n + len(b) > 900:
            out.append(Chunk("%s (source)" % path, "\n\n".join(cur)))
            cur, n = [], 0
        cur.append(b)
        n += len(b)
    if cur:
        out.append(Chunk("%s (source)" % path, "\n\n".join(cur)))
    return out


def load_project(root=ROOT):
    chunks = []
    files = [root / "README.md", root / "PLAN.md", root / "SECURITY.md"] + sorted((root / "docs").glob("*.md"))
    for f in files:
        if f.is_file():
            chunks += chunk_markdown(f.relative_to(root).as_posix(), f.read_text(encoding="utf-8", errors="ignore"))
    for f in ("src/snapping.h", "src/snapping.c"):
        p = root / f
        if p.is_file():
            chunks += chunk_code(f, p.read_text(encoding="utf-8", errors="ignore"))
    return chunks


# ---------------------------------------------------------------- web (opt-in, allowlisted, fixed pages)
# The question is never sent anywhere. Only these fixed public pages (and the abstracts of papers the
# project's own docs cite) are downloaded, then searched locally like everything else.
WEB_HOSTS = {"gcc.gnu.org", "clang.llvm.org", "export.arxiv.org", "arxiv.org"}
WEB_PAGES = [("GCC manual: Optimize Options", "https://gcc.gnu.org/onlinedocs/gcc/Optimize-Options.html"),
             ("Clang user manual", "https://clang.llvm.org/docs/UsersManual.html")]
WEB_TTL = 7 * 86400
WEB_MAX = 3_000_000
CACHE = ROOT / ".build" / "rag-web"


class _Allow(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            raise urllib.error.URLError("redirect to a host that is not allowlisted: %s" % newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _allowed(url):
    u = urllib.parse.urlparse(url)
    return u.scheme == "https" and u.hostname in WEB_HOSTS


def fetch(url, timeout=20):
    if not _allowed(url):
        raise ValueError("not an allowlisted https host: %s" % url)
    op = urllib.request.build_opener(_Allow)
    with op.open(urllib.request.Request(url, headers={"User-Agent": "fma-leak-rag/1.0"}), timeout=timeout) as r:
        data = r.read(WEB_MAX + 1)
    if len(data) > WEB_MAX:
        raise ValueError("page too large")
    return data.decode("utf-8", errors="ignore")


class _Text(html.parser.HTMLParser):
    """HTML -> markdown-ish text: headings kept as '#' lines so the page chunks by section."""
    SKIP = {"script", "style", "nav", "footer", "head", "noscript", "svg"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.h = [], 0, None

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif re.fullmatch(r"h[1-4]", tag):
            self.h = int(tag[1])
            self.out.append("\n" + "#" * self.h + " ")
        elif tag in ("p", "li", "dt", "dd", "pre", "br", "tr"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif re.fullmatch(r"h[1-4]", tag):
            self.h = None
            self.out.append("\n")

    def handle_data(self, d):
        if not self.skip:
            self.out.append(re.sub(r"\s+", " ", d) if self.h else d)


def html_to_markdown(src):
    p = _Text()
    p.feed(src)
    return re.sub(r"\n{3,}", "\n\n", "".join(p.out))


def _cached(key, producer):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / (re.sub(r"[^a-z0-9]+", "_", key.lower())[-100:] + ".txt")
    if f.is_file() and time.time() - f.stat().st_mtime < WEB_TTL:
        return f.read_text(encoding="utf-8")
    text = producer()
    f.write_text(text, encoding="utf-8")
    return text


def cited_arxiv_ids(chunks):
    return sorted({m for c in chunks for m in re.findall(r"arXiv:(\d{4}\.\d{4,5})", c.text)})


def load_web(project_chunks, notes=None):
    """Chunks from the allowlisted pages and from the abstracts of papers the project cites. A page that
    cannot be fetched is skipped and reported in `notes`, never invented."""
    out, notes = [], notes if notes is not None else []
    for title, url in WEB_PAGES:
        try:
            md = _cached(url, lambda u=url: html_to_markdown(fetch(u)))
            out += chunk_markdown(title, md, origin="web", url=url)
        except Exception as e:
            notes.append("Could not fetch %s (%s)" % (title, e))
    for aid in cited_arxiv_ids(project_chunks):
        url = "https://export.arxiv.org/api/query?id_list=" + aid
        try:
            xml = _cached(url, lambda u=url: fetch(u))
            t = re.findall(r"<title>(.*?)</title>", xml, re.S)
            s = re.findall(r"<summary>(.*?)</summary>", xml, re.S)
            if s:
                title = re.sub(r"\s+", " ", t[-1]).strip()
                out.append(Chunk("arXiv:%s: %s" % (aid, title), re.sub(r"\s+", " ", s[0]).strip(),
                                 "https://arxiv.org/abs/" + aid, "web"))
        except Exception as e:
            notes.append("Could not fetch arXiv:%s (%s)" % (aid, e))
    return out


# ---------------------------------------------------------------- retrieval
class Index:
    K1, B = 1.5, 0.75

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.n = len(self.chunks)
        self.avg = (sum(len(c.toks) for c in self.chunks) / self.n) if self.n else 1.0
        self.tf = [Counter(c.toks) for c in self.chunks]
        df = Counter(t for c in self.tf for t in c)
        self.idf = {t: math.log(1 + (self.n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    def search(self, query, k=6):
        """[(score, coverage, chunk)] best first. `coverage` is the share of the question's informative
        weight (idf) that this chunk contains: it is what the abstain gate reads, because a raw BM25 score
        has no scale of its own."""
        q = [t for t in tokens(query)]
        qset = set(q)
        total = sum(self.idf.get(t, math.log(1 + self.n)) for t in qset) or 1.0   # unseen words count as informative
        hits = []
        for i, c in enumerate(self.chunks):
            tf, dl, s, got = self.tf[i], len(c.toks), 0.0, 0.0
            for t in qset:
                f = tf.get(t, 0)
                if f:
                    idf = self.idf[t]
                    s += idf * f * (self.K1 + 1) / (f + self.K1 * (1 - self.B + self.B * dl / self.avg))
                    got += idf
            if s:
                hits.append((s, got / total, c))
        hits.sort(key=lambda h: -h[0])
        return hits[:k]


#: A question whose best passage contains less than this share of its informative words is not answered.
#: Chosen on tests/rag_questions.json (see docs/64-rag.md), not guessed.
MIN_COVERAGE = 0.30


def abstain(hits, run_given=False):
    return not run_given and (not hits or max(h[1] for h in hits) < MIN_COVERAGE)


# ---------------------------------------------------------------- verification
CITE = re.compile(r"\[S(\d+)\]")
NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?:e[+-]?\d+)?%?|\b2\^-?\d+")


def _norm_num(s):
    return s.replace(",", "").rstrip("%").rstrip(".")


def numbers_in(text):
    out = []
    for m in NUM.findall(text):
        n = _norm_num(m)
        if "^" in n or "." in n or len(n.lstrip("0")) >= 2:      # ignore bare single digits: list markers, "3 bullets"
            out.append(n)
    return out


def _sentences(answer):
    """Sentences and bullets. A citation after the full stop ("... path. [S6]") belongs to the sentence
    before it, and code blocks and lead-ins ending in a colon are not claims."""
    parts, fence = [], False
    for line in answer.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        line = re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", line).strip()
        if fence or not line or line.endswith(":"):
            continue
        parts += [p for p in re.split(r"(?<=[.!?])\s+(?=[A-Z`*])", line) if p.strip()]
    return parts


ABSTAIN_TEXT = "I can't answer that from the available sources."


def _support(sentence_words, source_tokens):
    return sum(w in source_tokens for w in sentence_words) / len(sentence_words)


def verify(answer, sources, question=""):
    """sources: {"S1": text, ...}. Mechanical checks only.

    Hard problems (the answer should be rewritten): a number that is in no source, a citation that does
    not exist, a sentence that shares too few words with the source it cites, or an UNCITED sentence the
    sources do not support. Soft note: an uncited sentence whose words all appear in the sources
    (`uncited`) -- a formatting lapse, not a fabrication. These checks cannot judge whether a cited
    passage really implies a sentence, only whether the sentence's words appear in it."""
    if answer.strip().startswith("I can't answer"):
        return {"abstained": True, "ok": True, "bad_numbers": [], "bad_citations": [], "uncited": [], "weak": []}
    pool = {_norm_num(n) for n in numbers_in(" ".join(sources.values()) + " " + question)}
    pool |= {_norm_num(m) for t in list(sources.values()) + [question] for m in re.findall(r"\d[\d,]*(?:\.\d+)?", t)}
    bad_numbers = sorted({n for n in numbers_in(CITE.sub("", answer)) if n not in pool})
    ids = {int(i) for i in CITE.findall(answer)}
    bad_cites = sorted(i for i in ids if "S%d" % i not in sources)
    everything = set(tokens(" ".join(sources.values()) + " " + question))
    uncited, weak = [], []
    for s in _sentences(answer):
        cites = [int(i) for i in CITE.findall(s)]
        words = [t for t in tokens(CITE.sub("", s)) if len(t) > 3]
        if len(words) < 4:
            continue                                   # a heading or a short lead-in
        if cites:
            src = set()
            for i in cites:
                src |= set(tokens(sources.get("S%d" % i, "")))
            if src and _support(words, src) < 0.45:
                weak.append(s[:140])
        elif _support(words, everything) >= 0.5:
            uncited.append(s[:140])                    # supported by the sources, just not cited
        else:
            weak.append(s[:140])                       # uncited and the sources do not support it
    return {"abstained": False, "ok": not (bad_numbers or bad_cites or weak),
            "bad_numbers": bad_numbers, "bad_citations": bad_cites, "uncited": uncited, "weak": weak}


def run_source(run):
    """The finished run as a source. It is data the user's own machine just produced."""
    parts = ["Run of: make %s" % str(run.get("target", "?"))[:40]]
    for c in (run.get("compilers") or [])[:8]:
        parts.append("Compiler %s: %s in %s s%s" % (str(c.get("name", "?"))[:60], "PASSED" if c.get("ok") else "FAILED",
                     str(c.get("secs", "?"))[:8], (". " + "; ".join(str(x) for x in c["out"][:6])[:300]) if c.get("out") else ""))
    log = str(run.get("log", ""))
    if len(log) > 5000:
        log = "…(earlier output omitted)…\n" + log[-5000:]
    parts.append("Output:\n" + log)
    return "\n".join(parts)


_index = {}


def get_index(web=False, notes=None):
    """Project index (rebuilt when any source file changes); with web=True, the web pages are added."""
    stamp = tuple(sorted((str(f), f.stat().st_mtime_ns) for f in
                         [ROOT / "README.md", ROOT / "PLAN.md", ROOT / "SECURITY.md", ROOT / "src/snapping.h", ROOT / "src/snapping.c"]
                         + list((ROOT / "docs").glob("*.md")) if f.is_file()))
    key = (stamp, web)
    if key not in _index:
        _index.clear()
        proj = load_project()
        _index[key] = Index(proj + (load_web(proj, notes) if web else []))
    return _index[key]
