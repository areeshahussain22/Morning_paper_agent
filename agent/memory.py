"""Memory repository. EVERY private query filters on user_id (isolation) and is written to memory_log.

Memory lifecycle (see docs/memory_lifecycle.md):
  save     : preferences (user edits / approved proposals), feedback, editions, reading history, source yield, checkpoints
  retrieve : at the start of every run (preferences, affinity, history exclusions, source yield)
  access   : only code scoped to the same user_id; no cross-user query exists in this module
  correct  : set_preference supersedes the old version (kept as history); feedback re-rating supersedes
  delete   : delete_user() removes all private rows for that user (right-to-erasure); article cache is public
"""
import hashlib
import json
from datetime import date

from .db import now

FB_UP, FB_DOWN, AFF_CLAMP = 0.6, -0.8, 3.0
PROPOSE_AT = -1.5


class Memory:
    def __init__(self, conn, user_id, run_id=None, read_enabled=True):
        self.c, self.user_id, self.run_id, self.read_enabled = conn, user_id, run_id, read_enabled

    # -- logging -----------------------------------------------------------------------------
    def _log(self, op, store, detail=""):
        self.c.execute("INSERT INTO memory_log(run_id,user_id,op,store,detail,ts) VALUES(?,?,?,?,?,?)",
                       (self.run_id, self.user_id, op, store, str(detail)[:300], now()))
        if op in ("read", "skip"):          # read-audit rows must not hold a write lock; write rows commit with their transaction
            self.c.commit()

    def _read(self, store, rows, empty):
        """Wrap a read: when retrieval is disabled (ablation) return `empty` and log a skip."""
        if not self.read_enabled:
            self._log("skip", store, "memory retrieval disabled")
            return empty
        self._log("read", store, f"n={len(rows) if hasattr(rows, '__len__') else rows}")
        return rows

    # -- users -------------------------------------------------------------------------------
    def ensure_user(self, display_name=None):
        r = self.c.execute("SELECT user_id FROM users WHERE user_id=?", (self.user_id,)).fetchone()
        if r:
            return False
        self.c.execute("INSERT INTO users(user_id,display_name,created_at) VALUES(?,?,?)",
                       (self.user_id, display_name or self.user_id, now()))
        self._log("write", "users", "created")
        self.c.commit()
        return True

    def user_exists(self):
        return self.c.execute("SELECT 1 FROM users WHERE user_id=?", (self.user_id,)).fetchone() is not None

    def delete_user(self):
        for t in ("feedback", "reading_history", "affinity", "source_yield", "checkpoints"):
            self.c.execute(f"DELETE FROM {t} WHERE user_id=?", (self.user_id,))
        self.c.execute("DELETE FROM edition_items WHERE edition_id IN (SELECT edition_id FROM editions WHERE user_id=?)",
                       (self.user_id,))
        for t in ("editions", "preferences"):
            self.c.execute(f"DELETE FROM {t} WHERE user_id=?", (self.user_id,))
        self.c.execute("DELETE FROM users WHERE user_id=?", (self.user_id,))
        self._log("write", "users", "deleted all private data")
        self.c.commit()

    # -- preferences (versioned) ---------------------------------------------------------------
    def current_prefs(self, kind=None, force=False):
        q, a = "SELECT * FROM preferences WHERE user_id=? AND status='current'", [self.user_id]
        if kind:
            q, a = q + " AND kind=?", a + [kind]
        rows = [dict(r) for r in self.c.execute(q + " ORDER BY kind, value", a)]
        if force:
            return rows
        return self._read("preferences", rows, [])

    def pref_history(self):
        return [dict(r) for r in self.c.execute(
            "SELECT * FROM preferences WHERE user_id=? ORDER BY pref_id", (self.user_id,))]

    def pending(self):
        return [dict(r) for r in self.c.execute(
            "SELECT * FROM preferences WHERE user_id=? AND status='pending_approval' ORDER BY pref_id", (self.user_id,))]

    def set_pref(self, kind, value, weight=1.0, reason="", origin="user", status="current"):
        value = value.strip().lower() if kind == "interest" else value.strip()
        cur = self.c.execute("SELECT * FROM preferences WHERE user_id=? AND kind=? AND value=? AND status='current'",
                             (self.user_id, kind, value)).fetchone()
        if cur and abs(cur["weight"] - weight) < 1e-9 and status == "current":
            return "unchanged"                                   # idempotent retry
        version = (cur["version"] + 1) if cur else 1
        if status == "current" and cur:
            self.c.execute("UPDATE preferences SET status='superseded', superseded_at=? WHERE pref_id=?",
                           (now(), cur["pref_id"]))
        self.c.execute("INSERT INTO preferences(user_id,kind,value,weight,status,origin,version,reason,created_at) "
                       "VALUES(?,?,?,?,?,?,?,?,?)",
                       (self.user_id, kind, value, weight, status, origin, version, reason, now()))
        self._log("write", "preferences", f"{kind}:{value} w={weight} v{version} {status}")
        self.c.commit()
        return "updated" if cur else "created"

    def remove_pref(self, kind, value, reason="removed by user"):
        value = value.strip().lower() if kind == "interest" else value.strip()
        n = self.c.execute("UPDATE preferences SET status='superseded', superseded_at=?, reason=COALESCE(reason,'')||? "
                           "WHERE user_id=? AND kind=? AND value=? AND status='current'",
                           (now(), f" [{reason}]", self.user_id, kind, value)).rowcount
        if n:
            self._log("write", "preferences", f"removed {kind}:{value}")
        self.c.commit()
        return n > 0

    def propose(self, kind, value, weight, reason):
        """Agent-originated change. Stays pending_approval; it never affects ranking until a human approves."""
        if self.c.execute("SELECT 1 FROM preferences WHERE user_id=? AND kind=? AND value=? AND status='pending_approval'",
                          (self.user_id, kind, value)).fetchone():
            return False
        self.set_pref(kind, value, weight, reason, origin="agent_proposal", status="pending_approval")
        return True

    def resolve(self, pref_id, approve):
        p = self.c.execute("SELECT * FROM preferences WHERE pref_id=? AND user_id=? AND status='pending_approval'",
                           (pref_id, self.user_id)).fetchone()
        if not p:
            return "not_found"
        if not approve:
            self.c.execute("UPDATE preferences SET status='rejected', superseded_at=? WHERE pref_id=?", (now(), pref_id))
            self._log("write", "preferences", f"rejected proposal {pref_id}")
            self.c.commit()
            return "rejected"
        cur = self.c.execute("SELECT * FROM preferences WHERE user_id=? AND kind=? AND value=? AND status='current'",
                             (self.user_id, p["kind"], p["value"])).fetchone()
        version = (cur["version"] + 1) if cur else 1
        if cur:
            self.c.execute("UPDATE preferences SET status='superseded', superseded_at=? WHERE pref_id=?", (now(), cur["pref_id"]))
        self.c.execute("UPDATE preferences SET status='current', version=? WHERE pref_id=?", (version, pref_id))
        self._log("write", "preferences", f"approved proposal {pref_id} -> v{version}")
        self.c.commit()
        return "approved"

    def fingerprint(self):
        """Hash of everything that legitimately changes an edition: current prefs + affinity."""
        prefs = [(p["kind"], p["value"], p["weight"]) for p in self.current_prefs(force=True)]
        aff = [(r["term"], round(r["weight"], 3)) for r in self.c.execute(
            "SELECT term, weight FROM affinity WHERE user_id=? ORDER BY term", (self.user_id,))]
        return hashlib.sha1(json.dumps([prefs, aff]).encode()).hexdigest()[:12]

    # -- feedback + affinity -------------------------------------------------------------------
    def affinity(self):
        rows = {r["term"]: r["weight"] for r in self.c.execute(
            "SELECT term, weight FROM affinity WHERE user_id=?", (self.user_id,))}
        return self._read("affinity", rows, {})

    def feedback_list(self):
        return [dict(r) for r in self.c.execute(
            "SELECT * FROM feedback WHERE user_id=? ORDER BY feedback_id", (self.user_id,))]

    def add_feedback(self, article_id, rating, note=""):
        """Idempotent. The article must have been shown to THIS user. Returns (status, detail)."""
        item = self.c.execute(
            "SELECT i.edition_id, i.breakdown_json, a.source_id FROM edition_items i "
            "JOIN editions e ON e.edition_id=i.edition_id JOIN articles a ON a.article_id=i.article_id "
            "WHERE e.user_id=? AND i.article_id=? ORDER BY e.edition_id DESC LIMIT 1",
            (self.user_id, article_id)).fetchone()
        if not item:
            return "rejected", "article was not shown to this user"
        if rating not in (-1, 1):
            return "rejected", "rating must be +1 or -1"
        terms = list(json.loads(item["breakdown_json"] or "{}").get("matched", [])) + [f"src:{item['source_id']}"]
        key = hashlib.sha1(f"{self.user_id}|{article_id}|{rating}".encode()).hexdigest()
        cur = self.c.execute("SELECT * FROM feedback WHERE user_id=? AND article_id=? AND status='current'",
                             (self.user_id, article_id)).fetchone()
        if cur and cur["rating"] == rating:
            self._log("skip", "feedback", "duplicate feedback ignored")
            return "duplicate", "same rating already recorded"
        if self.c.execute("SELECT 1 FROM feedback WHERE idem_key=?", (key,)).fetchone():
            # previously superseded identical rating: allow a re-rating by renaming the old key
            self.c.execute("UPDATE feedback SET idem_key=idem_key||'#old'||feedback_id WHERE idem_key=?", (key,))
        if cur:
            self.c.execute("UPDATE feedback SET status='superseded' WHERE feedback_id=?", (cur["feedback_id"],))
        self.c.execute("INSERT INTO feedback(user_id,article_id,edition_id,rating,note,terms_json,status,idem_key,ts) "
                       "VALUES(?,?,?,?,?,?,?,?,?)",
                       (self.user_id, article_id, item["edition_id"], rating, note, json.dumps(terms), "current", key, now()))
        self._log("write", "feedback", f"{article_id} rating={rating}")
        self._recompute_affinity()
        n = self._propose_changes()
        self.c.commit()
        return "recorded", f"{n} approval request(s) created" if n else "recorded"

    def _recompute_affinity(self):
        aff = {}
        for r in self.c.execute("SELECT rating, terms_json FROM feedback WHERE user_id=? AND status='current'", (self.user_id,)):
            for t in json.loads(r["terms_json"]):
                aff[t] = aff.get(t, 0.0) + (FB_UP if r["rating"] > 0 else FB_DOWN)
        self.c.execute("DELETE FROM affinity WHERE user_id=?", (self.user_id,))
        for t, w in aff.items():
            self.c.execute("INSERT INTO affinity(user_id,term,weight,updated_at) VALUES(?,?,?,?)",
                           (self.user_id, t, max(-AFF_CLAMP, min(AFF_CLAMP, w)), now()))
        self._log("write", "affinity", f"recomputed {len(aff)} terms")

    def _propose_changes(self):
        """Deterministic rule: repeated dislikes create an APPROVAL REQUEST; they never auto-change preferences."""
        n = 0
        prefs = {(p["kind"], p["value"]): p for p in self.current_prefs(force=True)}
        for r in self.c.execute("SELECT term, weight FROM affinity WHERE user_id=?", (self.user_id,)).fetchall():
            if r["weight"] > PROPOSE_AT:
                continue
            if r["term"].startswith("src:"):
                sid = r["term"][4:]
                if ("source_block", sid) not in prefs:
                    n += self.propose("source_block", sid, 1.0, f"you disliked several items from '{sid}'")
            elif ("interest", r["term"]) in prefs and prefs[("interest", r["term"])]["weight"] > 0.5:
                w = max(0.25, round(prefs[("interest", r["term"])]["weight"] / 2, 2))
                n += self.propose("interest", r["term"], w, f"repeated dislikes on '{r['term']}' items; lower its weight?")
        return n

    # -- editions & history ----------------------------------------------------------------------
    def shown_before(self, day):
        rows = {r[0] for r in self.c.execute(
            "SELECT i.article_id FROM edition_items i JOIN editions e ON e.edition_id=i.edition_id "
            "WHERE e.user_id=? AND e.edition_date<?", (self.user_id, day))}
        return self._read("reading_history", rows, set())

    def source_yield(self):
        rows = [dict(r) for r in self.c.execute("SELECT * FROM source_yield WHERE user_id=?", (self.user_id,))]
        return self._read("source_yield", rows, [])

    def current_edition(self, day=None):
        q, a = "SELECT * FROM editions WHERE user_id=? AND status='current'", [self.user_id]
        if day:
            q, a = q + " AND edition_date=?", a + [day]
        r = self.c.execute(q + " ORDER BY edition_date DESC, revision DESC LIMIT 1", a).fetchone()
        return dict(r) if r else None

    def editions(self):
        return [dict(r) for r in self.c.execute("SELECT * FROM editions WHERE user_id=? ORDER BY edition_id", (self.user_id,))]

    def edition_items(self, edition_id):
        rows = self.c.execute(
            "SELECT i.*, a.title, a.url, a.source_id, a.published_at, a.injection_flag FROM edition_items i "
            "JOIN articles a ON a.article_id=i.article_id JOIN editions e ON e.edition_id=i.edition_id "
            "WHERE i.edition_id=? AND e.user_id=? ORDER BY i.rank", (edition_id, self.user_id)).fetchall()
        return [dict(r) for r in rows]

    def mark_opened(self, article_id):
        shown = self.c.execute("SELECT 1 FROM reading_history WHERE user_id=? AND article_id=? AND event='shown'",
                               (self.user_id, article_id)).fetchone()
        if not shown:
            return False
        cur = self.c.execute("INSERT OR IGNORE INTO reading_history(user_id,article_id,edition_id,event,ts) "
                             "VALUES(?,?,NULL,'opened',?)", (self.user_id, article_id, now()))
        if cur.rowcount:
            self._log("write", "reading_history", f"opened {article_id}")
        self.c.commit()
        return True

    def reading_history(self):
        return [dict(r) for r in self.c.execute(
            "SELECT h.*, a.title FROM reading_history h JOIN articles a ON a.article_id=h.article_id "
            "WHERE h.user_id=? ORDER BY history_id", (self.user_id,))]

    def save_edition(self, day, fingerprint, mode, run_id, notes, items):
        """One transaction: supersede older current revision, insert edition+items+history+yield. Idempotent per run_id."""
        dup = self.c.execute("SELECT edition_id FROM editions WHERE user_id=? AND run_id=?", (self.user_id, run_id)).fetchone()
        if dup:
            return dup["edition_id"], False
        prev = self.c.execute("SELECT MAX(revision) FROM editions WHERE user_id=? AND edition_date=?",
                              (self.user_id, day)).fetchone()[0] or 0
        self.c.execute("UPDATE editions SET status='superseded' WHERE user_id=? AND edition_date=? AND status='current'",
                       (self.user_id, day))
        cur = self.c.execute("INSERT INTO editions(user_id,edition_date,revision,status,prefs_fingerprint,memory_mode,run_id,notes_json,created_at) "
                             "VALUES(?,?,?,?,?,?,?,?,?)",
                             (self.user_id, day, prev + 1, "current", fingerprint, mode, run_id, json.dumps(notes), now()))
        eid = cur.lastrowid
        for rank, it in enumerate(items, 1):
            self.c.execute("INSERT OR IGNORE INTO edition_items(edition_id,article_id,rank,score,breakdown_json,summary,summary_mode,flags_json,origin) "
                           "VALUES(?,?,?,?,?,?,?,?,?)",
                           (eid, it["article_id"], rank, it["score"],
                            json.dumps(dict(it["breakdown"], matched=it["matched"])), it["summary"], it["summary_mode"],
                            json.dumps(it["flags"]), it.get("origin", "feed")))
            self.c.execute("INSERT OR IGNORE INTO reading_history(user_id,article_id,edition_id,event,ts) VALUES(?,?,?,'shown',?)",
                           (self.user_id, it["article_id"], eid, now()))
            for interest in it["matched"]:
                self.c.execute("INSERT INTO source_yield(user_id,source_id,interest,hits,last_date) VALUES(?,?,?,1,?) "
                               "ON CONFLICT(user_id,source_id,interest) DO UPDATE SET hits=hits+1, last_date=excluded.last_date",
                               (self.user_id, it["source_id"], interest, day))
        self._log("write", "editions", f"edition {eid} rev {prev + 1} items={len(items)}")
        self.c.commit()
        return eid, True

    # -- checkpoints (working state) ------------------------------------------------------------
    def save_checkpoint(self, run_id, goal, step, state, status="running"):
        self.c.execute("INSERT INTO checkpoints(run_id,user_id,goal,step,state_json,status,updated_at) VALUES(?,?,?,?,?,?,?) "
                       "ON CONFLICT(run_id) DO UPDATE SET step=excluded.step, state_json=excluded.state_json, "
                       "status=excluded.status, updated_at=excluded.updated_at",
                       (run_id, self.user_id, goal, step, json.dumps(state)[:20000], status, now()))
        self.c.commit()

    def load_checkpoint(self, run_id):
        r = self.c.execute("SELECT * FROM checkpoints WHERE run_id=? AND user_id=?", (run_id, self.user_id)).fetchone()
        if not r:
            return None
        self._log("read", "checkpoints", f"{run_id} step={r['step']} status={r['status']}")
        return dict(r, state=json.loads(r["state_json"]))

    def last_failed_run(self):
        r = self.c.execute("SELECT run_id FROM checkpoints WHERE user_id=? AND status IN ('failed','running') "
                           "ORDER BY updated_at DESC LIMIT 1", (self.user_id,)).fetchone()
        return r["run_id"] if r else None
