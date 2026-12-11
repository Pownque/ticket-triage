"""Phase 5 - evaluation harness (PLAN.md §12).

Golden set (corpus/golden_set.json, agent-drafted labels pending editor
review) -> run the triage stage + KB retrieval over each case -> score:

  * category accuracy
  * priority exact + within-1
  * KB hit-rate@3 (any expected article in the top-3 retrieved)
  * average confidence, rule-override count
  * calibration (avg confidence when right vs when wrong)
  * optional advice citation coverage (--with-advice)

Every run writes an `eval_runs` row (metrics + full detail JSON in notes)
and prints a report.  Re-runnable after every prompt change: triage/advice
results are cached by (ticket, prompt_version, model), so re-running the
SAME version is free, and bumping the version forces fresh calls.

Cases whose expected_kb is [] are documented KB gaps: excluded from
hit-rate and reported as coverage findings (the eval tells us which
articles to write next).  Needs-info quality stays a manual 1-5 rubric
(PLAN §12) - the report points at where to review the advice cards.

The golden FILE is the source of truth (committed, diffable); the
`eval_cases` table stays reserved, unused.
"""

import datetime
import json
import re
from pathlib import Path

from . import kb as kb_store
from . import llm as llm_client
from . import recommend as recommend_engine
from . import triage as triage_engine

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
GOLDEN_FILE = ROOT / "corpus" / "golden_set.json"
KB_DIR = ROOT / "kb"
RULES_FILE = ROOT / "config" / "triage_rules.json"

PRI_ORDER = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}
TICKET_RE = re.compile(r"T-\d{4}")


class GoldenError(ValueError):
    """The golden set file is malformed or violates the §12 spec."""


def load_rules(path=None):
    path = Path(path) if path else RULES_FILE
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _kb_ids_on_disk():
    ids = set()
    for p in sorted(KB_DIR.glob("*.md")):
        m = re.search(r"^id:\s*(KB-\d+)", p.read_text(encoding="utf-8"), re.M)
        if m:
            ids.add(m.group(1))
    return ids


def load_golden(path=None):
    """Load + validate the golden set. Raises GoldenError on any violation."""
    path = Path(path) if path else GOLDEN_FILE
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise GoldenError(f"cannot read {path}: {e}") from e
    cases = data.get("cases")
    if not isinstance(cases, list) or not cases:
        raise GoldenError("golden set has no 'cases' list")
    if not 30 <= len(cases) <= 50:
        raise GoldenError(f"golden set has {len(cases)} cases; §12 range is 30-50")
    kb_ids = _kb_ids_on_disk()
    seen = set()
    for n, c in enumerate(cases, 1):
        tid = c.get("ticket_id", f"<case {n}>")
        if not isinstance(tid, str) or not TICKET_RE.fullmatch(tid):
            raise GoldenError(f"{tid}: ticket_id must look like T-0000")
        if tid in seen:
            raise GoldenError(f"{tid}: duplicate case")
        seen.add(tid)
        if c.get("category") not in triage_engine.TAXONOMY:
            raise GoldenError(f"{tid}: category {c.get('category')!r} not in taxonomy")
        if c.get("priority") not in PRI_ORDER:
            raise GoldenError(f"{tid}: priority {c.get('priority')!r} not P1-P4")
        if not str(c.get("priority_rationale", "")).strip():
            raise GoldenError(f"{tid}: missing priority_rationale")
        kbs = c.get("expected_kb")
        if not isinstance(kbs, list) or any(k not in kb_ids for k in kbs):
            raise GoldenError(f"{tid}: expected_kb contains unknown article ids")
    return data


# ---------------------------------------------------------------- scoring

def _is_degraded_tri(tri_row):
    return tri_row["priority"] is None


def score_case(case, tri_row, retrieved_ids, *, cached=False,
               advice_row=None, cited_ids=None):
    """Score one golden case against stored triage/retrieval/advice results."""
    r = {
        "ticket_id": case["ticket_id"],
        "expected_category": case["category"],
        "expected_priority": case["priority"],
        "expected_kb": list(case.get("expected_kb") or []),
        "priority_rationale": case.get("priority_rationale", ""),
        "case_notes": case.get("notes", ""),
        "cached": cached,
        "status": "scored",
    }
    degraded = _is_degraded_tri(tri_row)
    r["degraded"] = degraded
    r["got_category"] = tri_row["category"]
    r["got_priority"] = tri_row["priority"]
    r["urgency"] = tri_row["urgency"]
    r["impact"] = tri_row["impact"]
    r["confidence"] = None if degraded else tri_row["confidence"]
    r["override"] = bool("Rules:" in (tri_row["rationale"] or ""))
    r["rationale_head"] = (tri_row["rationale"] or "")[:160]

    if degraded:
        r["status"] = "degraded"
        r["cat_ok"] = r["pri_exact"] = r["pri_within1"] = None
        r["retrieved_kb"] = []
        r["kb_hit"] = None
        r["cited_kb"] = None
        r["cit_cov"] = None
        return r

    r["cat_ok"] = r["got_category"] == case["category"]
    r["pri_exact"] = r["got_priority"] == case["priority"]
    r["pri_within1"] = abs(PRI_ORDER[r["got_priority"]]
                           - PRI_ORDER[case["priority"]]) <= 1
    r["retrieved_kb"] = list(retrieved_ids)
    r["kb_hit"] = (bool(set(case.get("expected_kb") or []) & set(retrieved_ids))
                   if case.get("expected_kb") else None)
    if cited_ids is not None:
        r["cited_kb"] = list(cited_ids)
        r["cit_cov"] = (bool(set(case.get("expected_kb") or []) & set(cited_ids))
                        if case.get("expected_kb") else None)
    else:
        r["cited_kb"] = None
        r["cit_cov"] = None
    return r


def _mean(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 3) if vals else None


def aggregate(results):
    """Roll per-case results up into the metrics dict stored in eval_runs."""
    scored = [r for r in results if r["status"] == "scored"]
    degraded = [r for r in results if r["status"] == "degraded"]
    missing = [r for r in results if r["status"] == "missing-ticket"]

    def rate(pred, pool):
        return round(sum(1 for r in pool if pred(r)) / len(pool), 3) if pool else None

    cat_acc = rate(lambda r: r["cat_ok"], scored)
    pri_acc = rate(lambda r: r["pri_exact"], scored)
    pri_w1 = rate(lambda r: r["pri_within1"], scored)

    kb_pool = [r for r in scored if r["kb_hit"] is not None]
    kb_hit = rate(lambda r: r["kb_hit"], kb_pool)
    cit_pool = [r for r in scored if r.get("cit_cov") is not None]
    cit_cov = rate(lambda r: r["cit_cov"], cit_pool)

    correct = [r for r in scored if r["cat_ok"] and r["pri_exact"]]
    wrong = [r for r in scored if not (r["cat_ok"] and r["pri_exact"])]

    per_cat = {}
    for r in scored:
        d = per_cat.setdefault(r["expected_category"],
                               {"n": 0, "cat_ok": 0, "pri_exact": 0, "pri_within1": 0,
                                "kb_eligible": 0, "kb_hit": 0})
        d["n"] += 1
        d["cat_ok"] += int(r["cat_ok"])
        d["pri_exact"] += int(r["pri_exact"])
        d["pri_within1"] += int(r["pri_within1"])
        if r["kb_hit"] is not None:
            d["kb_eligible"] += 1
            d["kb_hit"] += int(r["kb_hit"])

    notable = []
    for r in results:
        if r["status"] == "degraded":
            notable.append({"ticket_id": r["ticket_id"], "kind": "degraded",
                            "detail": "triage degraded -> needs human review"})
        elif r["status"] == "missing-ticket":
            notable.append({"ticket_id": r["ticket_id"], "kind": "missing-ticket",
                            "detail": "golden case references a ticket not in the DB"})
        else:
            if not r["cat_ok"]:
                notable.append({"ticket_id": r["ticket_id"], "kind": "category",
                                "expected": r["expected_category"], "got": r["got_category"],
                                "u_i": f"u{r['urgency']}/i{r['impact']}",
                                "rationale_head": r["rationale_head"]})
            if not r["pri_within1"]:
                notable.append({"ticket_id": r["ticket_id"], "kind": "priority",
                                "expected": r["expected_priority"], "got": r["got_priority"],
                                "u_i": f"u{r['urgency']}/i{r['impact']}",
                                "within1": False, "rationale_head": r["rationale_head"]})
            elif not r["pri_exact"]:
                notable.append({"ticket_id": r["ticket_id"], "kind": "priority-within1-only",
                                "expected": r["expected_priority"], "got": r["got_priority"],
                                "u_i": f"u{r['urgency']}/i{r['impact']}",
                                "rationale_head": r["rationale_head"]})
            if r["kb_hit"] is False:
                notable.append({"ticket_id": r["ticket_id"], "kind": "kb-miss",
                                "expected": r["expected_kb"], "got": r["retrieved_kb"]})
            if r.get("cit_cov") is False:
                notable.append({"ticket_id": r["ticket_id"], "kind": "citation-miss",
                                "expected": r["expected_kb"], "got": r.get("cited_kb")})

    return {
        "n_cases": len(results),
        "n_scored": len(scored),
        "n_degraded": len(degraded),
        "n_missing": len(missing),
        "cat_accuracy": cat_acc,
        "pri_accuracy": pri_acc,
        "pri_within1": pri_w1,
        "kb_hit_rate": kb_hit,
        "kb_eligible": len(kb_pool),
        "cit_coverage": cit_cov,
        "cit_eligible": len(cit_pool),
        "avg_confidence": _mean([r["confidence"] for r in scored]),
        "overrides": sum(1 for r in scored if r["override"]),
        "calibration_correct": _mean([r["confidence"] for r in correct]),
        "calibration_incorrect": _mean([r["confidence"] for r in wrong]),
        "by_priority": {p: sum(1 for r in scored if r["got_priority"] == p)
                        for p in ("P1", "P2", "P3", "P4")},
        "per_category": per_cat,
        "notable_errors": notable,
        "kb_gaps": [r["ticket_id"] for r in results if not r["expected_kb"]],
    }


# ---------------------------------------------------------------- runner

def run_eval(conn, chat_fn, *, prompt_version=None, advise_version=None,
             with_advice=False, limit=None, golden=None, model=None,
             rules=None, write_row=True, verbose=True, advise_chat_fn=None):
    """Run the pipeline over the golden set; score; optionally write eval_runs.

    advise_chat_fn: optional separate chat callable for the advice stage —
    the CLI passes one with the larger advise_max_tokens budget (advice JSON
    is structurally longer than triage JSON; at the default 2048-token cap
    long responses truncate and degrade, see PLAN §18 phase-3 entry).
    """
    adv_chat = advise_chat_fn or chat_fn
    golden = golden if golden is not None else load_golden()
    rules = rules if rules is not None else load_rules()
    cfg = llm_client.load_config()
    model = model or cfg.get("model")
    prompt_version = prompt_version or triage_engine.PROMPT_VERSION
    advise_version = advise_version or recommend_engine.PROMPT_VERSION
    cases = golden["cases"]
    if limit:
        cases = cases[:limit]

    results = []
    for n, case in enumerate(cases, 1):
        tid = case["ticket_id"]
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (tid,)).fetchone()
        if row is None:
            results.append({"ticket_id": tid, "status": "missing-ticket",
                            "expected_category": case["category"],
                            "expected_priority": case["priority"],
                            "expected_kb": list(case.get("expected_kb") or [])})
            if verbose:
                print(f"[{n}/{len(cases)}] {tid} -> MISSING (not in DB)", flush=True)
            continue
        tri, cached = triage_engine.triage_ticket(
            conn, row, chat_fn, rules, model=model, prompt_version=prompt_version)
        retrieved = []
        if not _is_degraded_tri(tri):
            hits = kb_store.search(conn, f"{row['subject']}\n{row['body']}",
                                   category=tri["category"], k=3)
            retrieved = [h["id"] for h in hits]
        adv_row = cited = None
        if with_advice and not _is_degraded_tri(tri):
            adv_row, _ = recommend_engine.advise_ticket(
                conn, row, adv_chat, model=model, k=3, prompt_version=advise_version)
            if recommend_engine.is_degraded(adv_row):
                # Degraded advice must not stick: transient engine failures
                # (observed live: 7/38 in one batch) get one fresh retry,
                # which also self-heals a cached-degraded row on re-runs.
                adv_row, _ = recommend_engine.advise_ticket(
                    conn, row, adv_chat, model=model, k=3,
                    prompt_version=advise_version, force=True)
            if not recommend_engine.is_degraded(adv_row):
                cited = [x["kb_article_id"] for x in conn.execute(
                    "SELECT kb_article_id FROM recommendations"
                    " WHERE ticket_id = ? ORDER BY rank", (row["id"],))]
        r = score_case(case, tri, retrieved, cached=cached,
                       advice_row=adv_row, cited_ids=cited)
        results.append(r)
        if verbose:
            tag = "degraded" if r["status"] == "degraded" else (
                f"cat {'OK' if r['cat_ok'] else 'XX'} "
                f"pri {r['got_priority']}/exp {r['expected_priority']}"
                f"{' OK' if r['pri_exact'] else (' ~' if r['pri_within1'] else ' XX')} "
                f"kb {'HIT' if r['kb_hit'] else ('-' if r['kb_hit'] is None else 'MISS')}"
                + (" cached" if cached else ""))
            print(f"[{n}/{len(cases)}] {tid} -> {tag}", flush=True)

    summary = aggregate(results)
    summary["by_priority_expected"] = {
        p: sum(1 for c in cases if c["priority"] == p) for p in ("P1", "P2", "P3", "P4")}
    run_at = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    result = {
        "golden_version": golden.get("version", "?"),
        "prompt_version": prompt_version,
        "advise_version": advise_version if with_advice else None,
        "model": model,
        "run_at": run_at,
        "with_advice": with_advice,
        "summary": summary,
        "cases": results,
    }
    if write_row:
        notes = json.dumps({k: summary[k] for k in (
            "pri_within1", "calibration_correct", "calibration_incorrect",
            "overrides", "by_priority", "by_priority_expected", "per_category",
            "notable_errors", "kb_gaps", "n_degraded", "n_missing",
            "kb_eligible", "cit_coverage", "cit_eligible")}, ensure_ascii=False)
        conn.execute(
            "INSERT INTO eval_runs (prompt_version, model, run_at, cat_accuracy,"
            " pri_accuracy, kb_hit_rate, avg_confidence, notes) VALUES (?,?,?,?,?,?,?,?)",
            (prompt_version, model, run_at, summary["cat_accuracy"],
             summary["pri_accuracy"], summary["kb_hit_rate"],
             summary["avg_confidence"], notes))
        conn.commit()
    return result


# ---------------------------------------------------------------- report

def _pct(x):
    return f"{x * 100:.1f}%" if isinstance(x, (int, float)) else "n/a"


def render_report(result):
    s = result["summary"]
    lines = []
    lines.append(f"EVAL REPORT - {result['golden_version']} | {result['prompt_version']}"
                 f" @ {result['model']} | {result['run_at']}")
    if result.get("with_advice"):
        lines.append(f"advice stage: {result['advise_version']} (citation coverage scored)")
    lines.append("-" * 78)
    lines.append(f"cases: {s['n_cases']}  scored: {s['n_scored']}"
                 f"  degraded: {s['n_degraded']}  missing: {s['n_missing']}")
    lines.append(f"category accuracy   {_pct(s['cat_accuracy'])}"
                 f"   ({int((s['cat_accuracy'] or 0) * s['n_scored'])}/{s['n_scored']})")
    lines.append(f"priority exact      {_pct(s['pri_accuracy'])}"
                 f"   within-1: {_pct(s['pri_within1'])}")
    lines.append(f"KB hit-rate@3       {_pct(s['kb_hit_rate'])}"
                 f"   ({s['kb_eligible']} eligible, {len(s['kb_gaps'])} documented gaps)")
    if result.get("with_advice"):
        lines.append(f"citation coverage   {_pct(s['cit_coverage'])}"
                     f"   ({s['cit_eligible']} eligible)")
    lines.append(f"avg confidence      {s['avg_confidence'] if s['avg_confidence'] is not None else 'n/a'}"
                 f"   rule overrides: {s['overrides']}")
    lines.append(f"calibration         correct: {s['calibration_correct']}"
                 f"   incorrect: {s['calibration_incorrect']}")
    lines.append(f"got priorities: " + ", ".join(f"{k}={v}" for k, v in s["by_priority"].items()))
    lines.append("-" * 78)
    lines.append("per-case:")
    for r in result["cases"]:
        if r["status"] == "scored":
            kb = {True: "hit", False: "MISS", None: "-"}[r["kb_hit"]]
            cit = ""
            if r.get("cit_cov") is not None:
                cit = " cit=" + {True: "hit", False: "MISS"}[r["cit_cov"]]
            lines.append(
                f"  {r['ticket_id']}  cat {'OK ' if r['cat_ok'] else 'XX '}"
                f"pri {r['got_priority']}/{r['expected_priority']}"
                f"{'=' if r['pri_exact'] else ('~' if r['pri_within1'] else '!')}"
                f"  kb {kb:<4} conf {r['confidence']:.2f}"
                f"{' [cached]' if r['cached'] else ''}{cit}")
        else:
            lines.append(f"  {r['ticket_id']}  {r['status'].upper()}")
    lines.append("-" * 78)
    lines.append("per-category (scored):")
    for cat, d in sorted(s["per_category"].items()):
        lines.append(f"  {cat:<20} n={d['n']}  cat {d['cat_ok']}/{d['n']}"
                     f"  pri {d['pri_exact']}/{d['n']} (w1 {d['pri_within1']}/{d['n']})"
                     f"  kb {d['kb_hit']}/{d['kb_eligible']}")
    if s["notable_errors"]:
        lines.append("-" * 78)
        lines.append("notable errors:")
        for e in s["notable_errors"]:
            if e["kind"] in ("category", "priority", "priority-within1-only"):
                lines.append(f"  {e['ticket_id']} {e['kind']}: expected {e['expected']},"
                             f" got {e['got']} ({e['u_i']})")
            elif e["kind"] == "kb-miss":
                lines.append(f"  {e['ticket_id']} kb-miss: expected {e['expected']},"
                             f" retrieved {e['got']}")
            elif e["kind"] == "citation-miss":
                lines.append(f"  {e['ticket_id']} citation-miss: expected {e['expected']},"
                             f" cited {e['got']}")
            else:
                lines.append(f"  {e['ticket_id']} {e['kind']}: {e['detail']}")
    if s["kb_gaps"]:
        lines.append("-" * 78)
        lines.append(f"KB coverage gaps ({len(s['kb_gaps'])}) - write these articles next:")
        lines.append("  " + ", ".join(s["kb_gaps"]))
    lines.append("-" * 78)
    lines.append("needs-info quality: manual 1-5 rubric (PLAN §12) - review advice cards via")
    lines.append("the dashboard (#/ticket/<id>) or `triage.py show <id>` after a --with-advice run.")
    return "\n".join(lines)


# ---------------------------------------------------------------- dashboard

RUN_COLS = ("id", "prompt_version", "model", "run_at", "cat_accuracy",
            "pri_accuracy", "kb_hit_rate", "avg_confidence")


def eval_summary(conn, limit=10):
    """Recent eval_runs rows + parsed detail of the newest run (dashboard)."""
    limit = int(limit or 10)  # sqlite3 rejects a bound NULL in LIMIT ?
    runs = [dict(r) for r in conn.execute(
        "SELECT * FROM eval_runs ORDER BY id DESC LIMIT ?", (limit,))]
    latest = None
    if runs:
        head = {k: runs[0][k] for k in RUN_COLS}
        try:
            detail = json.loads(runs[0]["notes"] or "{}")
        except json.JSONDecodeError:
            detail = {}
        latest = {"run": head, "detail": detail}
    return {"runs": [{k: r[k] for k in RUN_COLS} for r in runs], "latest": latest}