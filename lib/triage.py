"""Triage pipeline: LLM proposal + deterministic rules (PLAN.md section 7).

"AI proposes, rules dispose": the model proposes category, subcategory,
urgency, impact, confidence and rationale in one structured call; this module
applies the fixed priority matrix and logged overrides (outage keywords,
security floor, VIP bump), computes the SLA target, and persists versioned
results. Degradation path: if the model response fails validation after one
retry, the ticket is marked for human review instead of crashing the batch.

Results are cached by (ticket, prompt_version, model) - re-running a batch
never re-spends the engine.
"""
from __future__ import annotations

import datetime
import json
import re
from collections import Counter

PROMPT_VERSION = "triage-v2"

PRIORITY_ORDER = ["P1", "P2", "P3", "P4"]

TAXONOMY = {
    "hardware": "physical equipment: laptops, phones, keyboards, screens, docks, "
                "mice/headsets, printer hardware faults, loaner equipment",
    "software": "applications and OS: crashes, updates, licenses, slow performance, "
                "disk space, sync clients (OneDrive/Teams), web-portal errors",
    "network": "connectivity: VPN, wifi, wired LAN, remote desktop/RDP, network shares "
               "and network printers, internet or site-wide outages",
    "email-calendar": "email and calendar: Outlook/desktop mail clients, mail flow and "
                      "bounces, mailbox limits, shared mailboxes, signatures, meeting "
                      "invites and delegates",
    "access-credentials": "identity and access: passwords, MFA/authenticators, account "
                          "lockouts, provisioning/deprovisioning, Windows Hello/PIN, "
                          "password vaults",
    "security": "security incidents and reports: phishing, suspicious links/emails/"
                "devices, credential compromise, lost devices, suspicious media, "
                "security-policy questions",
    "facilities-other": "everything else: onboarding logistics, office moves, badge/"
                        "physical access, conference-room AV, after-hours coverage, "
                        "equipment/peripheral requests",
}

SYSTEM_PROMPT = (
    "You are a senior IT support ticket triage agent. Classify the ticket and "
    "score urgency and impact using the anchored scales in the user message. "
    "Respond with ONLY a single JSON object - no markdown, no commentary. "
    "Score on merit: do not inflate for VIP status, emotional language, or "
    "secondary deadlines mentioned in passing - a rules engine handles "
    "requester status and category floors. When torn between two scale "
    "definitions, follow the definitions literally."
)

USER_PROMPT_TEMPLATE = """Classify this IT support ticket.

Categories - pick exactly one for "category":
{taxonomy_lines}

Score on two independent 1-4 scales. Follow the anchors literally; do not
inflate for tone, VIP status, or deadlines mentioned in passing.

- "urgency": how quickly the REQUESTER needs resolution
  (1 = whenever convenient: planning, requests with no deadline;
   2 = this week; degraded-but-workable; deadline days out;
   3 = fully blocked right now, same-day hard deadline, or active security risk;
   4 = immediately: org-wide outage, active compromise, critical business down)
  Rules:
  - policy / process / how-to / ETA questions -> 2 or less unless the asker is
    fully blocked right now
  - future-dated planning (onboarding, moves, audits, events) -> 2 or less
- "impact": how many people and how severe
  (1 = one person, minor, no work lost;
   2 = one person significantly blocked; OR degraded / intermittent /
       workable-around even if several people are affected;
   3 = multiple people fully blocked, OR one severe org-level outcome
       (account compromise, data exposure);
   4 = org-wide outage / critical business down)
  Rules:
  - a workaround exists (alternate device, web client, another room/floor)
    -> 2 or less
  - degradation (slow, intermittent, partial, quality loss) -> 2 or less
    unless it is org-wide
  - credential or account compromise, or org data exposure -> 3
  - lost/stolen device with a clear containment path and no confirmed
    exposure -> 2

Also provide:
- "subcategory": short 2-4 word label
- "confidence": float 0-1 for the category choice; 0.7 or less when the
  ticket lacks the detail needed to judge impact
- "rationale": 1-2 sentences justifying the urgency and impact scores

Ticket:
Subject: {subject}
Requester: {requester}{vip_note}
Body: {body}

Respond with JSON exactly in this shape:
{{"category": "...", "subcategory": "...", "urgency": 3, "impact": 2, "confidence": 0.85, "rationale": "..."}}"""


def build_messages(row):
    tax_lines = "\n".join(f"- {k}: {v}" for k, v in TAXONOMY.items())
    vip_note = " [VIP REQUESTER]" if row["requester_vip"] else ""
    user = USER_PROMPT_TEMPLATE.format(
        taxonomy_lines=tax_lines,
        subject=row["subject"],
        requester=row["requester"] or "unknown",
        vip_note=vip_note,
        body=row["body"],
    )
    return [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user}]


def extract_json(text):
    """Parse the first JSON object out of a model response (tolerates fences
    and surrounding chatter). Raises ValueError if there is none."""
    text = (text or "").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(1))
        except json.JSONDecodeError:
            pass
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError("no JSON object found in model response")


def validate_proposal(obj):
    """Strict validation of the model's proposal. Raises ValueError."""
    if not isinstance(obj, dict):
        raise ValueError("proposal is not a JSON object")
    cat = obj.get("category")
    if cat not in TAXONOMY:
        raise ValueError(f"category {cat!r} not in taxonomy")
    for scale in ("urgency", "impact"):
        v = obj.get(scale)
        if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 4:
            raise ValueError(f"{scale} {v!r} is not an integer 1-4")
    conf = obj.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not 0 <= conf <= 1:
        raise ValueError(f"confidence {conf!r} is not a number 0-1")
    rationale = obj.get("rationale")
    if not isinstance(rationale, str) or not rationale.strip():
        raise ValueError("rationale missing or empty")
    sub = obj.get("subcategory")
    return {"category": cat,
            "subcategory": str(sub).strip()[:60] if sub else "",
            "urgency": obj["urgency"], "impact": obj["impact"],
            "confidence": float(conf), "rationale": rationale.strip()}


def matrix_priority(u, i):
    """Fixed priority matrix: urgency x impact -> P1-P4."""
    if u >= 3 and i >= 3:
        return "P1"
    if u >= 3 or i >= 3:
        return "P2"
    if u + i >= 4:
        return "P3"
    return "P4"


def _bump_up(p):
    return PRIORITY_ORDER[max(0, PRIORITY_ORDER.index(p) - 1)]


def apply_rules(category, vip, text, u, i, rules):
    """Deterministic overrides on top of the matrix. Every override is
    returned as a human-readable note (logged into the rationale)."""
    notes = []
    p = matrix_priority(u, i)
    low = (text or "").lower()
    if any(k in low for k in rules.get("outage_keywords", [])):
        if p != "P1":
            notes.append(f"outage signal in text: {p} -> P1")
            p = "P1"
    if category == "security":
        floor = rules.get("security_min_priority", "P2")
        if PRIORITY_ORDER.index(p) > PRIORITY_ORDER.index(floor):
            notes.append(f"security floor: {p} -> {floor}")
            p = floor
    if vip and rules.get("vip_bump", True) and p != "P1":
        new_p = _bump_up(p)
        if new_p != p:
            notes.append(f"VIP requester: {p} -> {new_p}")
            p = new_p
    sla = rules.get("sla_targets", {}).get(p, "")
    return {"priority": p, "sla_target": sla, "override_notes": notes}


def get_cached(conn, ticket_id, prompt_version, model):
    return conn.execute(
        "SELECT * FROM triage_results WHERE ticket_id = ? AND prompt_version = ?"
        " AND model = ? ORDER BY id DESC LIMIT 1",
        (ticket_id, prompt_version, model)).fetchone()


def _save(conn, ticket_id, proposal, rules_out, *, model, prompt_version, error=None):
    now = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    if error is not None:
        cur = conn.execute(
            "INSERT INTO triage_results (ticket_id, category, subcategory, urgency,"
            " impact, priority, sla_target, rationale, confidence, model,"
            " prompt_version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ticket_id, None, None, None, None, None, None,
             f"needs human review: {error}", 0.0, model, prompt_version, now))
    else:
        rationale = proposal["rationale"]
        if rules_out["override_notes"]:
            rationale += "\nRules: " + "; ".join(rules_out["override_notes"])
        cur = conn.execute(
            "INSERT INTO triage_results (ticket_id, category, subcategory, urgency,"
            " impact, priority, sla_target, rationale, confidence, model,"
            " prompt_version, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (ticket_id, proposal["category"], proposal["subcategory"],
             proposal["urgency"], proposal["impact"], rules_out["priority"],
             rules_out["sla_target"], rationale, proposal["confidence"],
             model, prompt_version, now))
    conn.commit()
    return conn.execute("SELECT * FROM triage_results WHERE id = ?",
                        (cur.lastrowid,)).fetchone()


def triage_ticket(conn, row, chat_fn, rules, *, model,
                  prompt_version=PROMPT_VERSION, force=False):
    """Triage one ticket row. Returns (result_row, was_cached).

    chat_fn(messages) -> str is injected so tests never touch the network.
    One retry on invalid/failed proposals; then degrade to human review.
    """
    if not force:
        cached = get_cached(conn, row["id"], prompt_version, model)
        if cached is not None:
            return cached, True
    messages = build_messages(row)
    proposal, last_err = None, None
    for _attempt in range(2):
        try:
            proposal = validate_proposal(extract_json(chat_fn(messages)))
            break
        except Exception as e:
            last_err, proposal = e, None
    if proposal is None:
        return _save(conn, row["id"], None, None, model=model,
                     prompt_version=prompt_version, error=last_err), False
    rules_out = apply_rules(
        proposal["category"], bool(row["requester_vip"]),
        f"{row['subject']}\n{row['body']}",
        proposal["urgency"], proposal["impact"], rules)
    return _save(conn, row["id"], proposal, rules_out, model=model,
                 prompt_version=prompt_version), False


def queue_rows(conn, limit=None, category=None):
    """Latest triage result per ticket, priority-sorted (P1 first, then
    oldest-created first within a priority). Closed (completed) tickets
    are out of the work queue (alpha-0.0.3)."""
    q = ("SELECT t.id, t.subject, t.requester, t.requester_vip, t.created_at,"
         " r.priority, r.sla_target, r.category, r.confidence"
         " FROM tickets t JOIN triage_results r ON r.ticket_id = t.id"
         " WHERE r.id = (SELECT MAX(id) FROM triage_results r2"
         "                WHERE r2.ticket_id = t.id)"
         " AND t.status != 'closed'")
    p = []
    if category:
        q += " AND r.category = ?"
        p.append(category)
    q += (" ORDER BY CASE r.priority WHEN 'P1' THEN 1 WHEN 'P2' THEN 2"
          " WHEN 'P3' THEN 3 WHEN 'P4' THEN 4 ELSE 5 END, t.created_at ASC")
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q, p).fetchall()


def summarize(results):
    """results: list of (ticket_row, result_row, was_cached)."""
    by_pri = Counter((r["priority"] or "review") for _, r, _ in results)
    scored = [r["confidence"] for _, r, _ in results if r["category"]]
    return {
        "total": len(results),
        "by_priority": dict(by_pri),
        "avg_confidence": sum(scored) / len(scored) if scored else None,
        "override_count": sum(1 for _, r, _ in results
                              if r["rationale"] and "Rules:" in r["rationale"]),
        "cached": sum(1 for _, _, c in results if c),
    }