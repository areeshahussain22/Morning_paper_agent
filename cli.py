#!/usr/bin/env python3
"""Command-line interface.  python cli.py --help
Examples:
  python cli.py user create alice --name "Alice"
  python cli.py pref set alice interest "machine learning" --weight 1.0
  python cli.py edition alice --date 2025-03-10
  python cli.py show alice
  python cli.py feedback alice <article_id> up
  python cli.py approvals alice | python cli.py approve alice <pref_id> --yes/--no
  python cli.py status alice | python cli.py logs alice
Set AGENT_FEED_MODE=fixtures AGENT_FIXTURE_DAY=1 for the offline demo feeds.
"""
import argparse
import json
import sys
from datetime import date

from agent.agent import Agent, ToolFailure
from agent.config import CATALOG, Settings
from agent.db import connect
from agent.memory import Memory
from agent.status import export_markdown, snapshot


def print_state(mem, day):
    s = snapshot(mem, day)
    print(f"\n== STATE for {mem.user_id} ({day}) ==")
    print("Preferences (current):")
    for p in s["preferences"]:
        print(f"  [{p['pref_id']}] {p['kind']:<12} {p['value']:<22} weight={p['weight']} v{p['version']} ({p['origin']})")
    print("Approval required:" if s["pending"] else "Approval required: none")
    for p in s["pending"]:
        print(f"  [{p['pref_id']}] PENDING {p['kind']} {p['value']} -> weight {p['weight']}  because: {p['reason']}")
    print("Supporting evidence:")
    for e in s["evidence"]:
        print("  -", e)
    print(f"RECOMMENDED NEXT ACTION: {s['next_action']}\n  why: {s['why']}")


def print_edition(mem, ed):
    items = mem.edition_items(ed["edition_id"])
    print(f"\n=== Morning Paper {ed['edition_date']}  (edition #{ed['edition_id']} rev {ed['revision']}, memory={ed['memory_mode']}) ===")
    for n in json.loads(ed["notes_json"] or "[]"):
        print(f"NOTE: {n}")
    for it in items:
        print(f"\n{it['rank']}. {it['title']}   [{it['source_id']}, score {it['score']}, id {it['article_id']}]")
        print(f"   {it['summary']}")
        print(f"   link: {it['url']}   (summary: {it['summary_mode']})")
        for f in json.loads(it["flags_json"] or "[]"):
            print(f"   WARNING: {f}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Persistent AI Morning Paper Agent")
    sub = ap.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("user"); u.add_argument("op", choices=["create", "delete"]); u.add_argument("user"); u.add_argument("--name")
    p = sub.add_parser("pref"); p.add_argument("op", choices=["set", "remove", "list", "history"]); p.add_argument("user")
    p.add_argument("kind", nargs="?", choices=["interest", "source_boost", "source_block"]); p.add_argument("value", nargs="?")
    p.add_argument("--weight", type=float, default=1.0); p.add_argument("--reason", default="")
    e = sub.add_parser("edition"); e.add_argument("user"); e.add_argument("--date", default=str(date.today()))
    e.add_argument("--force", action="store_true"); e.add_argument("--resume"); e.add_argument("--no-export", action="store_true")
    sh = sub.add_parser("show"); sh.add_argument("user"); sh.add_argument("--date")
    f = sub.add_parser("feedback"); f.add_argument("user"); f.add_argument("article_id"); f.add_argument("rating", choices=["up", "down"]); f.add_argument("--note", default="")
    a = sub.add_parser("approvals"); a.add_argument("user")
    ap2 = sub.add_parser("approve"); ap2.add_argument("user"); ap2.add_argument("pref_id", type=int)
    g = ap2.add_mutually_exclusive_group(required=True); g.add_argument("--yes", action="store_true"); g.add_argument("--no", action="store_true")
    st = sub.add_parser("status"); st.add_argument("user"); st.add_argument("--date", default=str(date.today()))
    lg = sub.add_parser("logs"); lg.add_argument("user"); lg.add_argument("--n", type=int, default=25)
    sub.add_parser("sources")
    o = sub.add_parser("open"); o.add_argument("user"); o.add_argument("article_id")
    args = ap.parse_args(argv)

    s = Settings.from_env()
    conn = connect(s.db_path)
    if args.cmd == "sources":
        for k, v in CATALOG.items():
            print(f"{k:<10} {v['tier']:<10} {v['url']}")
        return 0
    mem = Memory(conn, args.user, read_enabled=True)

    if args.cmd == "user":
        if args.op == "create":
            print("created" if mem.ensure_user(args.name) else "already exists (state kept)")
        else:
            mem.delete_user(); print("deleted all private data for", args.user)
        return 0
    if not mem.user_exists():
        print(f"unknown user '{args.user}'. Create it: python cli.py user create {args.user}"); return 1

    if args.cmd == "pref":
        if args.op == "list":
            for r in mem.current_prefs(force=True): print(r["pref_id"], r["kind"], r["value"], r["weight"], f"v{r['version']}")
        elif args.op == "history":
            for r in mem.pref_history(): print(r["pref_id"], r["kind"], r["value"], r["weight"], f"v{r['version']}", r["status"], r["origin"], r["created_at"])
        elif args.op == "set":
            if args.kind in ("source_boost", "source_block") and args.value not in CATALOG:
                print("source must be one of:", ", ".join(CATALOG)); return 1
            print(mem.set_pref(args.kind, args.value, args.weight, args.reason or "user edit"))
        else:
            print("removed" if mem.remove_pref(args.kind, args.value) else "nothing to remove")
    elif args.cmd == "edition":
        agent = Agent(s, conn=conn)
        try:
            r = agent.run_edition(args.user, args.date, run_id=args.resume, force=args.force)
        except ToolFailure as ex:
            print(f"RUN FAILED (state saved): {ex}\nRetry with: python cli.py edition {args.user} --date {args.date} --resume <run_id from `status`>"); return 2
        if r["idempotent"]:
            print("(idempotent: this edition already exists for current memory state; nothing duplicated)")
        print_edition(mem, r["edition"])
        if not args.no_export:
            print("\nexported view:", export_markdown(mem, r["edition"]["edition_id"]))
        print(f"\nrun {r['run_id']}: tool_calls={r['tool_calls']} llm_calls={r['llm_calls']} elapsed={r['elapsed_s']}s")
    elif args.cmd == "show":
        ed = mem.current_edition(args.date)
        if not ed: print("no edition yet"); return 0
        print_edition(mem, ed)
    elif args.cmd == "feedback":
        status, detail = mem.add_feedback(args.article_id, 1 if args.rating == "up" else -1, args.note)
        print(status, "-", detail)
    elif args.cmd == "open":
        print("recorded" if mem.mark_opened(args.article_id) else "article was not shown to this user")
    elif args.cmd == "approvals":
        for p in mem.pending(): print(f"[{p['pref_id']}] {p['kind']} {p['value']} -> {p['weight']}  ({p['reason']})")
        if not mem.pending(): print("no pending approvals")
    elif args.cmd == "approve":
        print(mem.resolve(args.pref_id, approve=args.yes))
    elif args.cmd == "status":
        print_state(mem, args.date)
    elif args.cmd == "logs":
        for t in conn.execute("SELECT ts,tool,outcome,attempt,detail FROM tool_log WHERE user_id=? ORDER BY log_id DESC LIMIT ?", (args.user, args.n)):
            print(t["ts"], t["tool"], t["outcome"], f"attempt={t['attempt']}", t["detail"])
        print("-- decisions --")
        for d in conn.execute("SELECT ts,action,source,rationale FROM decisions WHERE user_id=? ORDER BY decision_id DESC LIMIT 10", (args.user,)):
            print(d["ts"], d["action"], d["source"], d["rationale"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
