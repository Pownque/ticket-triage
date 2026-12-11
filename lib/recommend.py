"""Grounded recommendation stage (PLAN.md §7-8, stages 4-6).

KB retrieval is deterministic (lib.kb keyword scoring); the LLM then
synthesizes resolution steps grounded ONLY in the retrieved articles and must
cite the article IDs it used. Citations outside the retrieved set are dropped
and noted ("ungrounded citation") - AI proposes, rules dispose, again.

Deterministic flags (security category, VIP requester, sensitive-data
patterns) are computed first and merged with LLM-suggested flags. Results are
versioned and cached by (ticket, prompt_version, model) in the advice table;
per-article rows go to recommendations (delete+insert per ticket - the latest
advice run owns them).

Degradation path mirrors triage: one retry on invalid output, then a
"needs human review" advice row instead of crashing a batch. A ticket with no
triage result is refused - classification first, recommendations second.
"""
from __future__ import annotations

import datetime
import json
import re

from . import kb as kb_store
from .triage import extract_json

PROMPT_VERSION = "advise-v3"

SYSTEM_PROMPT = (
    "You are a senior IT support engineer writing the resolution guidance an "
    "agent will follow. Ground every step in the provided KB articles and cite "
    "the article IDs you used. Respond with ONLY a single JSON object - no "
    "markdown fences, no commentary."
)

USER_PROMPT_TEMPLATE = """Write grounded resolution guidance for this IT support ticket.

Triage summary:
- Category: {category}
- Priority: {priority} (SLA target: {sla})
- Rationale: {rationale}

Ticket:
Subject: {subject}
Requester: {requester}{vip_note}
Body: {body}

Knowledge base articles retrieved for this ticket{kb_note}:
{kb_block}

Rules:
- Ground the resolution steps in the KB articles above; you may combine steps
  from several articles, but every step must trace to one of them.
- Keep "steps_md" concise: at most 6 numbered steps, 1-2 sentences each.
  Be specific and actionable; no filler, no restating the ticket.
- Cite ONLY the article IDs listed above. If no article is relevant, return an
  empty citations list and say so plainly in steps - never invent an article.
- If the ticket lacks detail needed to proceed, put the specific questions in
  "needs_info" (otherwise an empty list).
- "flags": at most 4 short labels (2-4 words each, lowercase, hyphen-separated
  where helpful) for anything an agent must not miss beyond the obvious
  (e.g. "security-sensitive", "data-handling", "multi-user-outage").
- "escalation": one line on when/where to escalate if the steps fail.
- "confidence": float 0-1 for the overall guidance.

Respond with JSON exactly in this shape:
{{"steps_md": "1. ...\\n2. ...", "citations": [{{"id": "KB-000", "why": "one short clause"}}], "needs_info": ["..."], "flags": ["..."], "escalation": "...", "confidence": 0.8}}"""


def build_advice_messages(row, tri, hits):
    vip_note = " [VIP REQUESTER]" if row["requester_vip"] else ""
    if hits:
        kb_note = f" ({len(hits)} best match(es)):"
        kb_block = "\n\n".join(
            f"### {h['id']}: {h['title']} (category: {h['category']}, "
            f"match score {h['score']:.1f})\n{h['body_md']}" for h in hits)
    else:
        kb_note = (": NONE retrieved - state that no runbook matches and keep "
                   "any general guidance explicitly ungrounded")
        kb_block = "(no articles retrieved)"
    user = USER_PROMPT_TEMPLATE.format(
        category=tri["category"] or "unknown",
        priority=tri["priority"] or "review",
        sla=tri["sla_target"] or "-",
        rationale=tri["rationale"] or "-",
        subject=row["subject"], requester=row["requester"] or "unknown",
        vip_note=vip_note, body=row["body"],
        kb_note=kb_note, kb_block=kb_block)
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user}]


def validate_advice(obj, allowed_ids):
    """Strict validation. Raises ValueError. Grounding is enforced here:
    citations outside allowed_ids are dropped into 'dropped_citations'."""
    if not isinstance(obj, dict):
        raise ValueError("advice is not a JSON object")
    steps = obj.get("steps_md")
    if not isinstance(steps, str) or not steps.strip():
        raise ValueError("steps_md missing or empty")
    citations, dropped, seen = [], [], set()
    for c in obj.get("citations") or []:
        cid = c.get("id") if isinstance(c, dict) else c
        why = (c.get("why") if isinstance(c, dict) else "") or ""
        if not isinstance(cid, str) or not cid.strip():
            continue
        cid = cid.strip()
        if cid not in allowed_ids or cid in seen:
            dropped.append(cid)
            continue
        seen.add(cid)
        citations.append({"id": cid, "why": str(why).strip()[:200]})
    needs_info = [str(q).strip()[:300]
                  for q in (obj.get("needs_info") or []) if str(q).strip()][:6]
    flags = [str(f).strip().lower()[:60]
             for f in (obj.get("flags") or []) if str(f).strip()][:8]
    escalation = str(obj.get("escalation") or "").strip()[:400]
    conf = obj.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        raise ValueError(f"confidence {conf!r} is not a number 0-1")
    return {"steps_md": steps.strip(), "citations": citations,
            "dropped_citations": dropped, "needs_info": needs_info,
            "flags": flags, "escalation": escalation,
            "confidence": float(conf)}


# Sensitive-data patterns: flags only, never blocks or mutates ticket content.
SENSITIVE_PATTERNS = (
    re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),                 # SSN-shaped
    re.compile(r"\b(?:\d[ -]?){13,19}\b"),                # card-shaped digit runs
    re.compile(r"password\s*[:=]\s*\S+", re.IGNORECASE),  # embedded credential
)


def compute_flags(row, tri, llm_flags):
    """Deterministic flags first (security, VIP, sensitive-data), then any
    LLM-suggested flags, deduped, order preserved."""
    flags = []
    if (tri["category"] or "") == "security":
        flags.append("security")
    if row["requester_vip"]:
        flags.append("vip")
    text = f"{row['subject']}\n{row['body']}"
    if any(p.search(text) for p in SENSITIVE_PATTERNS):
        flags.append("sensitive-data")
    for f in llm_flags or []:
        f = str(f).strip().lower()
        if f and f not in flags:
            flags.append(f)
    return flags


def get_cached_advice(conn, ticket_id, prompt_version, model):
    return conn.execute(
        "SELECT * FROM advice WHERE ticket_id = ? AND prompt_version = ?"
        " AND model = ? ORDER BY id DESC LIMIT 1",
        (ticket_id, prompt_version, model)).fetchone()


def is_degraded(advice_row):
    return (advice_row["steps_md"] or "").startswith("needs human review")


def _save(conn, row, tri, advice, hits_by_id, *, model, prompt_version,
          flags, error=None):
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    if error is not None:
        steps_md = f"needs human review: {error}"
        escalation, needs_info, confidence = "", [], 0.0
        notes, citations = str(error)[:300], []
    else:
        steps_md = advice["steps_md"]
        escalation = advice["escalation"]
        needs_info = advice["needs_info"]
        confidence = advice["confidence"]
        citations = advice["citations"]
        notes = ("dropped ungrounded citation(s): "
                 + ", ".join(advice["dropped_citations"]))[:300] \
            if advice["dropped_citations"] else ""
    cur = conn.execute(
        "INSERT INTO advice (ticket_id, triage_result_id, steps_md, escalation,"
        " needs_info, flags, confidence, notes, model, prompt_version,"
        " created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (row["id"], tri["id"], steps_md, escalation, json.dumps(needs_info),
         json.dumps(flags), confidence, notes, model, prompt_version, now))
    conn.execute("DELETE FROM recommendations WHERE ticket_id = ?", (row["id"],))
    for n, c in enumerate(citations, 1):
        h = hits_by_id.get(c["id"], {})
        conn.execute(
            "INSERT INTO recommendations (ticket_id, kb_article_id, score,"
            " rank, snippet) VALUES (?,?,?,?,?)",
            (row["id"], c["id"], h.get("score"), n, c["why"]))
    conn.commit()
    return conn.execute("SELECT * FROM advice WHERE id = ?",
                        (cur.lastrowid,)).fetchone()


def advise_ticket(conn, row, chat_fn, *, model, k=3, force=False,
                  prompt_version=PROMPT_VERSION):
    """Recommend for one TRIAGED ticket. Returns (advice_row, was_cached).

    chat_fn(messages) -> str is injected so tests never touch the network.
    Raises ValueError when the ticket has no triage result.
    """
    if not force:
        cached = get_cached_advice(conn, row["id"], prompt_version, model)
        if cached is not None:
            return cached, True
    tri = conn.execute(
        "SELECT * FROM triage_results WHERE ticket_id = ? ORDER BY id DESC"
        " LIMIT 1", (row["id"],)).fetchone()
    if tri is None:
        raise ValueError(f"{row['id']}: no triage result - "
                         f"run `triage.py run {row['id']}` first")
    hits = kb_store.search(conn, f"{row['subject']}\n{row['body']}",
                           category=tri["category"], k=k)
    hits_by_id = {h["id"]: h for h in hits}
    messages = build_advice_messages(row, tri, hits)
    advice, last_err = None, None
    for _attempt in range(2):
        try:
            advice = validate_advice(extract_json(chat_fn(messages)),
                                     set(hits_by_id))
            break
        except Exception as e:
            last_err, advice = e, None
    flags = compute_flags(row, tri, advice["flags"] if advice else [])
    if advice is None:
        return _save(conn, row, tri, None, hits_by_id, model=model,
                     prompt_version=prompt_version, flags=flags,
                     error=last_err), False
    return _save(conn, row, tri, advice, hits_by_id, model=model,
                 prompt_version=prompt_version, flags=flags), False


def batch_candidates(conn, prompt_version, model, limit=10):
    """Triaged tickets without advice for this (prompt_version, model),
    highest priority first (P1 before P2...), oldest-created within a tier.
    Closed (completed) tickets are out of the work queue (alpha-0.0.3)."""
    return conn.execute(
        "SELECT t.* FROM tickets t"
        " JOIN triage_results r ON r.ticket_id = t.id"
        " WHERE r.id = (SELECT MAX(id) FROM triage_results r2"
        "                WHERE r2.ticket_id = t.id)"
        " AND t.status != 'closed'"
        " AND t.id NOT IN (SELECT ticket_id FROM advice"
        "                   WHERE prompt_version = ? AND model = ?)"
        " ORDER BY CASE r.priority WHEN 'P1' THEN 1 WHEN 'P2' THEN 2"
        "          WHEN 'P3' THEN 3 WHEN 'P4' THEN 4 ELSE 5 END,"
        " t.created_at ASC LIMIT ?",
        (prompt_version, model, int(limit))).fetchall()


def summarize_advice(results):
    """results: list of (advice_row, was_cached, n_citations)."""
    good = [a for a, _, _ in results if not is_degraded(a)]
    confs = [a["confidence"] for a in good]
    return {
        "total": len(results),
        "with_citations": sum(1 for _, _, n in results if n > 0),
        "needs_review": sum(1 for a, _, _ in results if is_degraded(a)),
        "avg_confidence": sum(confs) / len(confs) if confs else None,
        "cached": sum(1 for _, c, _ in results if c),
        "total_flags": sum(len(json.loads(a["flags"] or "[]"))
                           for a, _, _ in results),
        "total_needs_info": sum(len(json.loads(a["needs_info"] or "[]"))
                                for a, _, _ in results),
        "ungrounded_notes": sum(1 for a, _, _ in results
                                if a["notes"] and a["notes"].startswith("dropped")),
    }
