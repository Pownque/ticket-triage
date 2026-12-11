"""Plain-text output formatting for the CLI."""
from __future__ import annotations

import json


def format_ticket_list(rows, note=""):
    if not rows:
        return "no tickets match"
    header = f"{'ID':<8} {'CREATED':<19} {'REQUESTER':<22} {'VIP':<4} {'STATUS':<8} SUBJECT"
    lines = [header, "-" * 96]
    for r in rows:
        subj = r["subject"]
        if len(subj) > 58:
            subj = subj[:55] + "..."
        req = r["requester"] or "-"
        if len(req) > 20:
            req = req[:19] + "..."
        vip = "*" if r["requester_vip"] else ""
        lines.append(f"{r['id']:<8} {(r['created_at'] or '-'):<19} {req:<22} "
                     f"{vip:<4} {r['status']:<8} {subj}")
    out = "\n".join(lines)
    if note:
        out += f"\n\n{note}"
    return out


def format_ticket(row):
    lines = [
        f"{row['id']}   [{row['status']}]{'   VIP' if row['requester_vip'] else ''}",
        f"Subject:    {row['subject']}",
        f"Requester:  {row['requester'] or '-'}",
        f"Created:    {row['created_at'] or '-'}",
        f"Imported:   {row['imported_at']}",
        f"Source:     {row['source']}",
        "-" * 72,
        row["body"],
    ]
    return "\n".join(lines)


def format_triage_card(res, note=""):
    head = "--- TRIAGE" + (f" ({note})" if note else "") + " ---"
    lines = [head]
    if res["category"]:
        sub = f" ({res['subcategory']})" if res["subcategory"] else ""
        lines.append(f"Category:    {res['category']}{sub}")
        lines.append(f"Priority:    {res['priority']}   SLA: {res['sla_target']}"
                     f"   [urgency {res['urgency']} / impact {res['impact']}]")
        lines.append(f"Confidence:  {res['confidence']:.2f}")
    else:
        lines.append("Category:    [needs human review]")
        lines.append("Priority:    [needs human review]")
    lines.append("Rationale:")
    lines.append(res["rationale"] or "-")
    return "\n".join(lines)


def format_queue(rows):
    if not rows:
        return "queue is empty - run `triage.py run --batch` first"
    header = (f"{'#':<4} {'PRI':<4} {'SLA':<15} {'CATEGORY':<20} {'ID':<8} "
              f"{'VIP':<4} {'CONF':<5} SUBJECT")
    lines = [header, "-" * 100]
    for n, r in enumerate(rows, 1):
        subj = r["subject"]
        if len(subj) > 44:
            subj = subj[:41] + "..."
        conf = f"{r['confidence']:.2f}" if r["confidence"] is not None else "-"
        lines.append(f"{n:<4} {(r['priority'] or 'REV'):<4} {(r['sla_target'] or '-'):<15} "
                     f"{(r['category'] or 'review'):<20} {r['id']:<8} "
                     f"{'*' if r['requester_vip'] else '':<4} {conf:<5} {subj}")
    return "\n".join(lines)


def format_advice_card(adv, reco_rows=()):
    lines = [f"--- RECOMMENDATIONS ({adv['prompt_version']}, {adv['model']}) ---"]
    if reco_rows:
        lines.append("Matched runbooks:")
        for r in reco_rows:
            score = f" (score {r['score']:.1f})" if r["score"] is not None else ""
            why = f" - {r['snippet']}" if r["snippet"] else ""
            lines.append(f"  {r['rank']}. {r['kb_article_id']}{score}{why}")
    else:
        lines.append("Matched runbooks: none cited")
    lines.append("Resolution steps (grounded in KB):")
    for ln in (adv["steps_md"] or "-").splitlines():
        lines.append("  " + ln)
    if adv["escalation"]:
        lines.append(f"Escalation: {adv['escalation']}")
    needs = json.loads(adv["needs_info"] or "[]")
    if needs:
        lines.append("Needs info:")
        lines.extend(f"  - {q}" for q in needs)
    flags = json.loads(adv["flags"] or "[]")
    if flags:
        lines.append("Flags: " + ", ".join(flags))
    lines.append(f"Confidence: {adv['confidence']:.2f}")
    if adv["notes"]:
        lines.append(f"Notes: {adv['notes']}")
    return "\n".join(lines)