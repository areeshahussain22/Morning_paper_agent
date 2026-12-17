-- Persistent memory schema for the Morning Paper Agent.
-- SQLite is the AUTHORITATIVE store. Markdown/HTML exports are read-only views and are never read back.
-- Every private table carries user_id and every repository function filters on it (isolation).
-- status columns ('current' / 'superseded') preserve history instead of overwriting it.

CREATE TABLE IF NOT EXISTS users(
  user_id      TEXT PRIMARY KEY,
  display_name TEXT,
  created_at   TEXT NOT NULL
);

-- LONG-TERM: interests and source preferences, versioned.
CREATE TABLE IF NOT EXISTS preferences(
  pref_id       INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id       TEXT NOT NULL REFERENCES users(user_id),
  kind          TEXT NOT NULL CHECK(kind IN ('interest','source_boost','source_block')),
  value         TEXT NOT NULL,
  weight        REAL NOT NULL DEFAULT 1.0,
  status        TEXT NOT NULL CHECK(status IN ('current','superseded','pending_approval','rejected')),
  origin        TEXT NOT NULL CHECK(origin IN ('user','agent_proposal')),
  version       INTEGER NOT NULL,
  reason        TEXT,
  created_at    TEXT NOT NULL,
  superseded_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_pref_current
  ON preferences(user_id, kind, value) WHERE status='current';
CREATE UNIQUE INDEX IF NOT EXISTS ux_pref_pending
  ON preferences(user_id, kind, value) WHERE status='pending_approval';

-- SOURCE KNOWLEDGE: public article cache (no private user data inside).
CREATE TABLE IF NOT EXISTS articles(
  article_id     TEXT PRIMARY KEY,
  url            TEXT UNIQUE NOT NULL,
  title          TEXT NOT NULL,
  source_id      TEXT NOT NULL,
  published_at   TEXT,
  snippet        TEXT,
  content_hash   TEXT,
  fetched_at     TEXT NOT NULL,
  injection_flag INTEGER NOT NULL DEFAULT 0
);

-- EPISODIC: editions with revisions. A regenerated edition supersedes, never deletes.
CREATE TABLE IF NOT EXISTS editions(
  edition_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id           TEXT NOT NULL REFERENCES users(user_id),
  edition_date      TEXT NOT NULL,
  revision          INTEGER NOT NULL,
  status            TEXT NOT NULL CHECK(status IN ('current','superseded')),
  prefs_fingerprint TEXT NOT NULL,
  memory_mode       TEXT NOT NULL,
  run_id            TEXT NOT NULL,
  notes_json        TEXT,
  created_at        TEXT NOT NULL,
  UNIQUE(user_id, edition_date, revision)
);
CREATE TABLE IF NOT EXISTS edition_items(
  item_id        INTEGER PRIMARY KEY AUTOINCREMENT,
  edition_id     INTEGER NOT NULL REFERENCES editions(edition_id),
  article_id     TEXT NOT NULL REFERENCES articles(article_id),
  rank           INTEGER NOT NULL,
  score          REAL NOT NULL,
  breakdown_json TEXT,
  summary        TEXT,
  summary_mode   TEXT,
  flags_json     TEXT,
  origin         TEXT NOT NULL DEFAULT 'feed',
  UNIQUE(edition_id, article_id)
);

CREATE TABLE IF NOT EXISTS reading_history(
  history_id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id    TEXT NOT NULL REFERENCES users(user_id),
  article_id TEXT NOT NULL REFERENCES articles(article_id),
  edition_id INTEGER,
  event      TEXT NOT NULL CHECK(event IN ('shown','opened')),
  ts         TEXT NOT NULL,
  UNIQUE(user_id, article_id, event)
);

-- LONG-TERM: feedback. One current rating per (user, article); a changed rating supersedes.
CREATE TABLE IF NOT EXISTS feedback(
  feedback_id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id     TEXT NOT NULL REFERENCES users(user_id),
  article_id  TEXT NOT NULL REFERENCES articles(article_id),
  edition_id  INTEGER NOT NULL,
  rating      INTEGER NOT NULL CHECK(rating IN (-1,1)),
  note        TEXT,
  terms_json  TEXT NOT NULL,
  status      TEXT NOT NULL CHECK(status IN ('current','superseded')),
  idem_key    TEXT NOT NULL,
  ts          TEXT NOT NULL,
  UNIQUE(idem_key)
);
CREATE UNIQUE INDEX IF NOT EXISTS ux_feedback_current
  ON feedback(user_id, article_id) WHERE status='current';

-- DERIVED from current feedback by deterministic code (recomputed, therefore idempotent).
CREATE TABLE IF NOT EXISTS affinity(
  user_id    TEXT NOT NULL,
  term       TEXT NOT NULL,
  weight     REAL NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY(user_id, term)
);

-- LONG-TERM: which sources produced selected articles for which interest (drives later fetch plans).
CREATE TABLE IF NOT EXISTS source_yield(
  user_id   TEXT NOT NULL,
  source_id TEXT NOT NULL,
  interest  TEXT NOT NULL,
  hits      INTEGER NOT NULL DEFAULT 0,
  last_date TEXT,
  PRIMARY KEY(user_id, source_id, interest)
);

-- WORKING STATE: bounded checkpoint so an interrupted run can resume.
CREATE TABLE IF NOT EXISTS checkpoints(
  run_id     TEXT PRIMARY KEY,
  user_id    TEXT NOT NULL,
  goal       TEXT NOT NULL,
  step       TEXT NOT NULL,
  state_json TEXT NOT NULL,
  status     TEXT NOT NULL CHECK(status IN ('running','done','failed')),
  updated_at TEXT NOT NULL
);

-- AUDIT LOGS
CREATE TABLE IF NOT EXISTS tool_log(
  log_id      INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id      TEXT, user_id TEXT, tool TEXT NOT NULL, args_json TEXT,
  outcome     TEXT NOT NULL CHECK(outcome IN ('ok','error')),
  attempt     INTEGER, detail TEXT, duration_ms REAL, ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memory_log(
  log_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, user_id TEXT, op TEXT NOT NULL CHECK(op IN ('read','write','skip')),
  store  TEXT NOT NULL, detail TEXT, ts TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS decisions(
  decision_id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, user_id TEXT, observation_json TEXT, action TEXT NOT NULL,
  source TEXT NOT NULL CHECK(source IN ('llm','rule','llm_rejected')),
  rationale TEXT, ts TEXT NOT NULL
);
