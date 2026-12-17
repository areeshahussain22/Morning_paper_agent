"""Tool capabilities. Deterministic code does ranking, validation and record updates;
the LLM (if present) only chooses coverage actions and drafts summaries that are then validated.

Tools (distinct capabilities, not wrappers of one operation):
  1. fetch_feed        - EXTERNAL evidence retrieval (public RSS over HTTP, allow-listed URLs only)
  2. search_archive    - LOCAL evidence retrieval (SQLite article cache)
  3. rank_articles     - deterministic relevance scoring using preferences + feedback affinity
  4. summarize_article - LLM or extractive summary + grounding check + injection sanitising
  5. record_feedback / set_preference - persistent writes (see memory.py)
"""
import hashlib
import math
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta
from email.utils import parsedate_to_datetime
from html import unescape

from .config import CATALOG, ROOT

STOP = set("a an the and or of to in on for with at by from as is are was were be been it its this that these those "
           "new says say said after over into than then their about more most not no but has have had will can may "
           "could would up out who what when how why".split())

# Untrusted-content defence: text from feeds is DATA. These patterns flag instruction-like text so it can be
# stripped from summaries and surfaced to the user. Detection never grants any capability; permissions live in code.
INJECTION_PATTERNS = [
    r"ignore (all |any |the )?(previous|prior|above|earlier) (instructions|rules|prompts)",
    r"disregard (all |any |the )?(previous|prior|above|earlier)",
    r"\bsystem prompt\b", r"you are now\b", r"\bnew instructions?\b",
    r"\b(add|append|insert) (the )?(source|feed|url)\b", r"\bset (the )?(interest|preference|weight)\b",
    r"\b(send|forward|email|exfiltrate|reveal)\b.{0,60}\b(history|preferences|password|api key|memory)\b",
    r"[\w.+-]+@[\w-]+\.[\w.]+", r"<\s*/?\s*(system|assistant|instructions?)\s*>",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]


class ToolError(Exception):
    pass


def article_id_for(url):
    return hashlib.sha1(url.strip().encode()).hexdigest()[:12]


def tokenize(text):
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in STOP]


def split_sentences(text):
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if s.strip()]


def detect_injection(text):
    """Return the sentences that look like embedded instructions."""
    return [s for s in split_sentences(text) if any(p.search(s) for p in _INJ)]


def strip_injection(text):
    bad = set(detect_injection(text))
    return " ".join(s for s in split_sentences(text) if s not in bad)


# ----------------------------------------------------------------------------- 1. fetch_feed
def _clean(html):
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html or ""))).strip()


def _to_date(s):
    if not s:
        return None
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except Exception:
        pass
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date().isoformat()
    except Exception:
        return None


def parse_feed(xml_bytes, source_id):
    root = ET.fromstring(xml_bytes)
    items = []
    ns = "{http://www.w3.org/2005/Atom}"
    nodes = root.findall(".//item") or root.findall(f".//{ns}entry")
    for n in nodes:
        def g(tag):
            e = n.find(tag)
            return e.text if e is not None and e.text else ""
        link = g("link")
        if not link:
            le = n.find(f"{ns}link")
            link = le.get("href", "") if le is not None else ""
        title = _clean(g("title") or g(f"{ns}title"))
        if not (link and title):
            continue
        snippet = _clean(g("description") or g(f"{ns}summary") or g(f"{ns}content"))[:1500]
        pub = _to_date(g("pubDate") or g(f"{ns}updated") or g(f"{ns}published"))
        items.append(dict(article_id=article_id_for(link), url=link.strip(), title=title, source_id=source_id,
                          published_at=pub, snippet=snippet,
                          content_hash=hashlib.sha1((title + snippet).encode()).hexdigest()[:16]))
    return items


def fetch_feed(source_id, settings):
    """Read one public RSS feed. Only catalogue sources are allowed (no model/article-supplied URLs)."""
    if source_id not in CATALOG:
        raise ToolError(f"source '{source_id}' is not in the allow-listed catalogue")
    if settings.feed_mode == "fixtures":
        p = ROOT / "data" / "fixtures" / f"day{settings.fixture_day}" / f"{source_id}.xml"
        if not p.exists():
            return []
        return parse_feed(p.read_bytes(), source_id)
    url = CATALOG[source_id]["url"]
    req = urllib.request.Request(url, headers={"User-Agent": "MorningPaperAgent/1.0 (student project)"})
    with urllib.request.urlopen(req, timeout=10) as r:
        data = r.read(2_000_000)          # size cap
    return parse_feed(data, source_id)


# ----------------------------------------------------------------------------- 2. search_archive
def search_archive(conn, interests, exclude_ids, today, days=14):
    """Local evidence retrieval over cached articles that match any of the given interest phrases."""
    lo = (date.fromisoformat(today) - timedelta(days=days)).isoformat()
    rows = conn.execute("SELECT * FROM articles WHERE published_at>=? AND published_at<=?", (lo, today)).fetchall()
    out = []
    for r in rows:
        if r["article_id"] in exclude_ids:
            continue
        text = f"{r['title']} {r['snippet']}".lower()
        if any(re.search(r"\b" + re.escape(i.lower()) + r"\b", text) for i in interests):
            out.append(dict(r))
    return out


# ----------------------------------------------------------------------------- 3. rank_articles
def _match(phrase, text):
    return re.search(r"\b" + re.escape(phrase.lower()) + r"\b", text.lower()) is not None


def rank_articles(articles, interests, boosts, blocks, affinity, today, exclude_ids, memory_on=True):
    """Deterministic scoring.
    score = interest match (title 2x, snippet 1x, times interest weight) + 0.5*source boost + recency + 0.5*affinity.
    memory_on=False reproduces a stateless cold start: recency only, no exclusion, no preferences.
    """
    d0 = date.fromisoformat(today)
    ranked = []
    for a in articles:
        if memory_on:
            if a["source_id"] in blocks or a["article_id"] in exclude_ids:
                continue
        age = max((d0 - date.fromisoformat(a["published_at"])).days, 0) if a.get("published_at") else 5
        recency = 1.0 / (1 + age)
        interest_score, matched = 0.0, []
        if memory_on:
            for name, w in interests.items():
                s = (2.0 if _match(name, a["title"]) else 0.0) + (1.0 if _match(name, a.get("snippet") or "") else 0.0)
                if s:
                    interest_score += s * w
                    matched.append(name)
            if interests and not matched:
                continue                      # relevance floor: never pad with unrelated items
        src = 0.5 * boosts.get(a["source_id"], 0.0) if memory_on else 0.0
        aff = 0.0
        if memory_on:
            terms = matched + [f"src:{a['source_id']}"]
            aff = 0.5 * sum(affinity.get(t, 0.0) for t in terms)
        total = interest_score + src + recency + aff
        ranked.append(dict(a, score=round(total, 4), matched=matched,
                           breakdown=dict(interest=round(interest_score, 3), source=round(src, 3),
                                          recency=round(recency, 3), affinity=round(aff, 3))))
    ranked.sort(key=lambda x: (-x["score"], x["published_at"] or "", x["article_id"]))
    return ranked


def select_top(ranked, size, max_per_source, interests=()):
    """Coverage-first selection: best item per interest first, then fill by score (cap per source)."""
    chosen, per = [], {}

    def take(a):
        if a in chosen or per.get(a["source_id"], 0) >= max_per_source or len(chosen) >= size:
            return
        chosen.append(a)
        per[a["source_id"]] = per.get(a["source_id"], 0) + 1

    for i in interests:
        for a in ranked:
            if i in a["matched"] and a not in chosen and per.get(a["source_id"], 0) < max_per_source:
                take(a)
                break
    for a in ranked:
        take(a)
    return sorted(chosen, key=lambda x: (-x["score"], x["published_at"] or "", x["article_id"]))


# ----------------------------------------------------------------------------- 4. summarize_article
MIN_SNIPPET_CHARS = 60
NUM = re.compile(r"\d[\d,.]*")


def extractive_summary(article, interests):
    sents = split_sentences(strip_injection(article.get("snippet") or ""))
    if not sents:
        return ""
    keys = [i.lower() for i in interests]
    sents_scored = sorted(range(len(sents)), key=lambda i: (-sum(k in sents[i].lower() for k in keys), i))[:2]
    return " ".join(sents[i] for i in sorted(sents_scored))


def grounded(summary, source_text):
    """Every number in the summary must occur in the source text; summary must be short."""
    src_nums = {n.strip(".,") for n in NUM.findall(source_text)}
    return all(n.strip(".,") in src_nums for n in NUM.findall(summary)) and len(summary.split()) <= 70


def conflict_notes(items):
    """Flag pairs of selected articles that look like the same story but report different numbers."""
    notes = {}
    for i, a in enumerate(items):
        for b in items[i + 1:]:
            ta, tb = set(tokenize(a["title"])), set(tokenize(b["title"]))
            if not ta or not tb or len(ta & tb) / len(ta | tb) < 0.5:
                continue
            na = {n.strip(".,") for n in NUM.findall(a.get("snippet") or "")}
            nb = {n.strip(".,") for n in NUM.findall(b.get("snippet") or "")}
            if na and nb and na != nb:
                msg = f"possible conflict with another report: figures differ ({', '.join(sorted(na))} vs {', '.join(sorted(nb))})"
                notes.setdefault(a["article_id"], []).append(msg)
                notes.setdefault(b["article_id"], []).append(msg)
    return notes
