"""Simple web interface (stdlib only). Run:  python -m web.app   then open http://127.0.0.1:8000
Binds to localhost only. NOTE: no authentication (single-machine demo); isolation is enforced in the data layer by
user_id scoping. All feed-derived text is HTML-escaped before display (feeds are untrusted)."""
import json
import urllib.parse
from datetime import date
from html import escape as h
from http.server import BaseHTTPRequestHandler, HTTPServer

from agent.agent import Agent, ToolFailure
from agent.config import CATALOG, Settings
from agent.db import connect
from agent.memory import Memory
from agent.status import export_markdown, snapshot

CSS = """body{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;color:#1b1b1b}
.card{border:1px solid #d6d6d6;border-radius:8px;padding:.8rem 1rem;margin:.7rem 0}.warn{color:#9a3b00;font-weight:600}
.next{background:#eef6ff;border-color:#9cc3ff}.approve{background:#fff6e5;border-color:#f0b84d}
small{color:#555}button{margin-right:.3rem}table{border-collapse:collapse}td,th{border:1px solid #ddd;padding:.25rem .5rem;font-size:.85rem}"""


def page(title, body):
    return f"<!doctype html><meta charset=utf-8><title>{h(title)}</title><style>{CSS}</style>{body}".encode()


class Handler(BaseHTTPRequestHandler):
    settings = Settings.from_env()

    def _conn(self):
        return connect(self.settings.db_path)

    def _send(self, body, code=200, ctype="text/html; charset=utf-8", headers=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, to):
        self._send(b"", 303, headers={"Location": to})

    def log_message(self, *a):
        pass

    # ---------------------------------------------------------------------------------- GET
    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        parts = [p for p in u.path.split("/") if p]
        conn = self._conn()
        try:
            if not parts:
                users = [r["user_id"] for r in conn.execute("SELECT user_id FROM users ORDER BY user_id")]
                links = "".join(f"<li><a href='/u/{h(x)}'>{h(x)}</a></li>" for x in users) or "<li>no users yet</li>"
                return self._send(page("Morning Paper", f"<h1>Morning Paper Agent</h1><ul>{links}</ul>"
                    "<form method=post action='/create'><input name=user placeholder='new user id' required>"
                    "<button>Create user</button></form>"))
            if parts[0] == "u" and len(parts) == 2:
                return self._dashboard(conn, parts[1], q.get("date", [str(date.today())])[0], q.get("msg", [""])[0])
            if parts[0] == "u" and len(parts) == 3 and parts[2] == "logs":
                return self._logs(conn, parts[1])
            if parts[0] == "open":
                user, aid = q.get("u", [""])[0], q.get("a", [""])[0]
                mem = Memory(conn, user)
                row = conn.execute("SELECT url FROM articles WHERE article_id=?", (aid,)).fetchone()
                if row and mem.mark_opened(aid) and row["url"].startswith(("http://", "https://")):
                    return self._redirect(row["url"])
                return self._send(page("Not found", "<p>Article was not shown to this user.</p>"), 404)
            self._send(page("Not found", "<p>Not found</p>"), 404)
        finally:
            conn.close()

    def _dashboard(self, conn, user, day, msg):
        mem = Memory(conn, user)
        if not mem.user_exists():
            return self._send(page("Unknown", "<p>Unknown user.</p>"), 404)
        s = snapshot(mem, day)
        b = [f"<h1>Morning Paper - {h(user)}</h1><p><a href='/'>all users</a> | <a href='/u/{h(user)}/logs'>logs</a> | date "
             f"<form style='display:inline' method=get><input name=date value='{h(day)}' size=10><button>go</button></form></p>"]
        if msg:
            b.append(f"<div class=card>{h(msg)}</div>")
        b.append(f"<div class='card next'><b>Recommended next action:</b> {h(s['next_action'])}<br><small>why: {h(s['why'])}</small></div>")
        b.append("<div class=card><b>Supporting evidence</b><ul>" + "".join(f"<li>{h(e)}</li>" for e in s["evidence"]) + "</ul></div>")
        if s["pending"]:
            for p in s["pending"]:
                b.append(f"<div class='card approve'><b>Approval required:</b> {h(p['kind'])} <code>{h(p['value'])}</code> -> weight {p['weight']}"
                         f"<br><small>{h(p['reason'])}</small><form method=post action='/u/{h(user)}/approve'>"
                         f"<input type=hidden name=pref_id value={p['pref_id']}><button name=decision value=yes>Approve</button>"
                         f"<button name=decision value=no>Reject</button></form></div>")
        rows = "".join(f"<tr><td>{p['kind']}</td><td>{h(p['value'])}</td><td>{p['weight']}</td><td>v{p['version']}</td><td>{p['origin']}</td></tr>" for p in s["preferences"])
        b.append(f"<div class=card><b>Current preferences</b><table><tr><th>kind</th><th>value</th><th>weight</th><th>version</th><th>origin</th></tr>{rows}</table>"
                 f"<form method=post action='/u/{h(user)}/pref'><select name=kind><option>interest</option><option>source_boost</option><option>source_block</option></select> "
                 f"<input name=value placeholder='value (sources: {h(', '.join(CATALOG))})' required> <input name=weight value=1.0 size=4>"
                 f"<button name=op value=set>Save</button><button name=op value=remove>Remove</button></form></div>")
        b.append(f"<form method=post action='/u/{h(user)}/generate'><input type=hidden name=date value='{h(day)}'><button>Generate edition for {h(day)}</button></form>")
        ed = s["edition"]
        if ed:
            b.append(f"<h2>Edition {h(ed['edition_date'])} (rev {ed['revision']}, memory {h(ed['memory_mode'])})</h2>")
            for n in s["notes"]:
                b.append(f"<div class=card><span class=warn>Note:</span> {h(n)}</div>")
            for it in s["items"]:
                flags = "".join(f"<div class=warn>Warning: {h(f)}</div>" for f in json.loads(it["flags_json"] or "[]"))
                b.append(f"<div class=card><b>{it['rank']}. {h(it['title'])}</b> <small>[{h(it['source_id'])} | score {it['score']} | {h(it['summary_mode'])}]</small>"
                         f"<p>{h(it['summary'])}</p>{flags}<a href='/open?u={h(user)}&a={it['article_id']}' target=_blank rel=noopener>Read original</a>"
                         f"<form method=post action='/u/{h(user)}/feedback' style='display:inline;margin-left:1rem'>"
                         f"<input type=hidden name=article value={it['article_id']}><button name=rating value=up>+1</button><button name=rating value=down>-1</button></form></div>")
        self._send(page("Morning Paper", "".join(b)))

    def _logs(self, conn, user):
        mem = Memory(conn, user)
        if not mem.user_exists():
            return self._send(page("Unknown", "<p>Unknown user.</p>"), 404)
        t = "".join(f"<tr><td>{h(r['ts'])}</td><td>{h(r['tool'])}</td><td>{r['outcome']}</td><td>{r['attempt']}</td><td>{h(r['detail'] or '')}</td></tr>"
                    for r in conn.execute("SELECT * FROM tool_log WHERE user_id=? ORDER BY log_id DESC LIMIT 60", (user,)))
        d = "".join(f"<tr><td>{h(r['ts'])}</td><td>{r['action']}</td><td>{r['source']}</td><td>{h(r['rationale'] or '')}</td></tr>"
                    for r in conn.execute("SELECT * FROM decisions WHERE user_id=? ORDER BY decision_id DESC LIMIT 20", (user,)))
        m = "".join(f"<tr><td>{h(r['ts'])}</td><td>{r['op']}</td><td>{h(r['store'])}</td><td>{h(r['detail'] or '')}</td></tr>"
                    for r in conn.execute("SELECT * FROM memory_log WHERE user_id=? ORDER BY log_id DESC LIMIT 60", (user,)))
        self._send(page("Logs", f"<h1>Logs for {h(user)}</h1><p><a href='/u/{h(user)}'>back</a></p><h3>Tool calls</h3><table>{t}</table>"
                                f"<h3>Decisions</h3><table>{d}</table><h3>Memory reads/writes</h3><table>{m}</table>"))

    # ---------------------------------------------------------------------------------- POST
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        form = {k: v[0] for k, v in urllib.parse.parse_qs(self.rfile.read(n).decode()).items()}
        parts = [p for p in self.path.split("/") if p]
        conn = self._conn()
        try:
            if parts == ["create"]:
                user = "".join(c for c in form.get("user", "") if c.isalnum() or c in "-_")[:32]
                if user:
                    Memory(conn, user).ensure_user()
                return self._redirect(f"/u/{user}" if user else "/")
            if len(parts) == 3 and parts[0] == "u":
                user, action = parts[1], parts[2]
                mem = Memory(conn, user)
                if not mem.user_exists():
                    return self._send(page("Unknown", "<p>Unknown user.</p>"), 404)
                msg = ""
                if action == "generate":
                    day = form.get("date") or str(date.today())
                    try:
                        r = Agent(self.settings, conn=conn).run_edition(user, day)
                        export_markdown(mem, r["edition"]["edition_id"])
                        msg = "Edition already current for this memory state (nothing duplicated)." if r["idempotent"] else f"Edition generated (run {r['run_id']})."
                    except ToolFailure as e:
                        msg = f"Run failed; progress was saved. Press Generate again to resume. ({e})"
                        failed = mem.last_failed_run()
                        if failed:
                            try:
                                r = Agent(self.settings, conn=conn).run_edition(user, day, run_id=failed)
                                msg = f"Run {failed} resumed from checkpoint and completed."
                            except ToolFailure as e2:
                                msg = f"Run failed again; state preserved: {e2}"
                    return self._redirect(f"/u/{user}?date={day}&msg={urllib.parse.quote(msg)}")
                if action == "feedback":
                    st, detail = mem.add_feedback(form.get("article", ""), 1 if form.get("rating") == "up" else -1)
                    msg = f"Feedback {st}: {detail}"
                elif action == "approve":
                    msg = "Proposal " + mem.resolve(int(form.get("pref_id", "0") or 0), form.get("decision") == "yes")
                elif action == "pref":
                    kind, value = form.get("kind", "interest"), form.get("value", "").strip()
                    if kind != "interest" and value not in CATALOG:
                        msg = "Unknown source id."
                    elif form.get("op") == "remove":
                        msg = "Removed." if mem.remove_pref(kind, value) else "Nothing to remove."
                    else:
                        try:
                            msg = "Preference " + mem.set_pref(kind, value, float(form.get("weight", "1") or 1), "web edit")
                        except ValueError:
                            msg = "Weight must be a number."
                return self._redirect(f"/u/{user}?msg={urllib.parse.quote(msg)}")
            self._send(page("Not found", "<p>Not found</p>"), 404)
        finally:
            conn.close()


def main():
    s = Settings.from_env()
    print(f"Morning Paper web UI on http://127.0.0.1:8000  (db={s.db_path}, feeds={s.feed_mode}, llm={'on' if s.api_key else 'fallback'})")
    HTTPServer(("127.0.0.1", 8000), Handler).serve_forever()


if __name__ == "__main__":
    main()
