"""Plain-text output formatting for the CLI."""
from __future__ import annotations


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