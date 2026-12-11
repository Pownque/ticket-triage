"""KB article store: markdown runbooks in kb/ synced into SQLite (PLAN.md §8).

The markdown files under kb/ are the source of truth - versioned, reviewable,
diffable. `kb sync` upserts them into the kb_articles table; retrieval is
deterministic keyword scoring (title x3, tags x2, body x1 capped, category
bonus) - no embeddings, no dependencies, per house convention (stdlib only).

Every article must carry front matter:

    ---
    id: KB-000
    title: ...
    category: <taxonomy category>
    tags: comma, separated
    version: 1
    ---

Articles are drafts until IT review: each carries a "> Status: draft" line in
its body; nothing here is presented as published procedure.
"""
from __future__ import annotations

import datetime
import os
import re
from collections import Counter

FRONT_MATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.DOTALL)

# Minimal function-word stoplist for query scoring. Deliberately small -
# Phase 5's eval harness is where retrieval quality gets tuned.
STOPWORDS = frozenset("""
a an and are as at be but by can could did do does doesn for from had has have
how i if in is it its me my not of on or our please so than that the their them
then there these they this to was we were what when where which who will with
would you your cant wont dont im
""".split())


class KBArticleError(ValueError):
    pass


def tokenize(text):
    """Lowercase alphanumeric words, stop words and single chars removed."""
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
            if len(w) > 1 and w not in STOPWORDS]


def parse_article_text(text, source="<string>"):
    """Parse front matter + body. Raises KBArticleError on malformed input."""
    m = FRONT_MATTER_RE.match(text.lstrip("\ufeff"))
    if not m:
        raise KBArticleError(f"{source}: missing '---' front matter block")
    meta = {}
    for line in m.group(1).splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip()
    missing = [k for k in ("id", "title", "category") if not meta.get(k)]
    if missing:
        raise KBArticleError(f"{source}: front matter missing {', '.join(missing)}")
    try:
        version = int(meta.get("version", 1))
    except ValueError:
        raise KBArticleError(f"{source}: version is not an integer") from None
    tags = [t.strip() for t in meta.get("tags", "").split(",") if t.strip()]
    body = text[m.end():].strip()
    if not body:
        raise KBArticleError(f"{source}: empty body after front matter")
    return {"id": meta["id"], "title": meta["title"],
            "category": meta["category"], "tags": tags,
            "version": version, "body_md": body}


def parse_article_file(path):
    with open(path, encoding="utf-8") as f:
        return parse_article_text(f.read(), source=os.path.basename(path))


def load_articles(kb_dir):
    """All parseable *.md in kb_dir, sorted by filename; ids must be unique."""
    arts = []
    for name in sorted(os.listdir(kb_dir)):
        if name.lower().endswith(".md"):
            arts.append(parse_article_file(os.path.join(kb_dir, name)))
    seen = set()
    for a in arts:
        if a["id"] in seen:
            raise KBArticleError(f"duplicate article id {a['id']} in {kb_dir}")
        seen.add(a["id"])
    return arts


def sync(conn, kb_dir):
    """Upsert every kb/*.md into kb_articles. Idempotent. Returns article ids."""
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    arts = load_articles(kb_dir)
    for a in arts:
        conn.execute(
            "INSERT INTO kb_articles (id, title, category, tags, body_md,"
            " version, updated_at) VALUES (?,?,?,?,?,?,?)"
            " ON CONFLICT(id) DO UPDATE SET title=excluded.title,"
            " category=excluded.category, tags=excluded.tags,"
            " body_md=excluded.body_md, version=excluded.version,"
            " updated_at=excluded.updated_at",
            (a["id"], a["title"], a["category"], ",".join(a["tags"]),
             a["body_md"], a["version"], now))
    conn.commit()
    return [a["id"] for a in arts]


def list_articles(conn):
    return conn.execute("SELECT * FROM kb_articles ORDER BY id").fetchall()


def score_article(article, query_tokens, category=None):
    """Deterministic keyword score. Returns (score, matched_tokens).

    Per query token: title hit +3, tag hit +2, body hit +1 (capped at 3 per
    token). A category-match bonus of +2 applies only when at least one term
    actually hit - so an unrelated article can never ride the bonus alone.
    """
    title_tokens = set(tokenize(article["title"]))
    tag_tokens = set(tokenize(article["tags"] or ""))
    body_counts = Counter(tokenize(article["body_md"]))
    score, matched = 0.0, set()
    for t in set(query_tokens):
        if t in title_tokens:
            score += 3.0
            matched.add(t)
        if t in tag_tokens:
            score += 2.0
            matched.add(t)
        n = body_counts.get(t, 0)
        if n:
            score += float(min(n, 3))
            matched.add(t)
    if matched and category and (article["category"] or "") == category:
        score += 2.0
    return score, matched


def search(conn, text, category=None, k=5, min_score=1.0):
    """Top-k KB articles for free text + optional category hint.

    Returns list of dicts: id, title, category, score, body_md, matched.
    """
    tokens = tokenize(text)
    if not tokens:
        return []
    hits = []
    for a in conn.execute("SELECT * FROM kb_articles").fetchall():
        s, matched = score_article(a, tokens, category)
        if s >= min_score:
            hits.append((s, a["id"], a, sorted(matched)))
    hits.sort(key=lambda h: (-h[0], h[1]))
    return [{"id": h[2]["id"], "title": h[2]["title"],
             "category": h[2]["category"], "score": h[0],
             "body_md": h[2]["body_md"], "matched": h[3]}
            for h in hits[:max(1, int(k))]]
