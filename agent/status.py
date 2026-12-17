"""Current state, recommended next action, supporting evidence, required approval (shared by CLI and web)."""
import json
from pathlib import Path

from .config import ROOT
from .memory import Memory


def snapshot(mem: Memory, day):
    prefs = mem.current_prefs(force=True)
    pending = mem.pending()
    ed = mem.current_edition(day)
    latest = ed or mem.current_edition()
    items = mem.edition_items(latest["edition_id"]) if latest else []
    rated = {f["article_id"] for f in mem.feedback_list() if f["status"] == "current"}
    unrated = [i for i in items if i["article_id"] not in rated]
    notes = json.loads(latest["notes_json"]) if latest and latest["notes_json"] else []
    failed = mem.last_failed_run()
    ck = mem.load_checkpoint(failed) if failed else None

    if ck and ck["status"] != "done":
        action, why = f"Resume interrupted run {failed} (last step: {ck['step']}).", "A checkpoint exists with unfinished work."
    elif pending:
        action, why = f"Review {len(pending)} pending approval request(s) before the next edition.", "Agent-proposed preference changes do not apply until approved."
    elif not ed:
        action, why = f"Generate the edition for {day}.", "No current edition exists for this date."
    elif unrated:
        action, why = f"Rate {len(unrated)} unrated item(s) so tomorrow's edition adapts.", "Feedback updates the learned affinity used by ranking."
    elif notes:
        action, why = "Add a keyword or preferred source for thin topics.", notes[0]
    else:
        action, why = "Nothing pending. Come back for the next edition.", "Edition is current and all items were rated."
    evidence = [f"{len(prefs)} current preference(s); history rows: {len(mem.pref_history())}",
                f"{len([f for f in mem.feedback_list() if f['status'] == 'current'])} current feedback record(s)",
                f"{len(mem.editions())} edition revision(s) stored"]
    if latest:
        evidence.append(f"latest edition #{latest['edition_id']} ({latest['edition_date']} rev {latest['revision']}, memory={latest['memory_mode']}, run {latest['run_id']})")
    return dict(preferences=prefs, pending=pending, edition=latest, items=items, notes=notes,
                next_action=action, why=why, approval_required=bool(pending), evidence=evidence)


def export_markdown(mem: Memory, edition_id, out_dir=None):
    """Read-only VIEW of the edition. The database stays authoritative; exports are never read back."""
    ed = next(e for e in mem.editions() if e["edition_id"] == edition_id)
    items = mem.edition_items(edition_id)
    lines = [f"# Morning Paper - {ed['edition_date']} (revision {ed['revision']}, {ed['status']})",
             f"_user: {ed['user_id']} | generated {ed['created_at']} | run {ed['run_id']} | memory: {ed['memory_mode']}_", ""]
    for n in json.loads(ed["notes_json"] or "[]"):
        lines.append(f"> NOTE: {n}")
    for it in items:
        flags = json.loads(it["flags_json"] or "[]")
        lines += [f"## {it['rank']}. {it['title']}",
                  f"Source: {it['source_id']} | published {it['published_at']} | score {it['score']} | summary: {it['summary_mode']}",
                  it["summary"], f"Link: {it['url']}"]
        lines += [f"WARNING: {f}" for f in flags]
        lines.append("")
    out = Path(out_dir or ROOT / "outputs") / mem.user_id
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{ed['edition_date']}_rev{ed['revision']}.md"
    p.write_text("\n".join(lines))
    return p
