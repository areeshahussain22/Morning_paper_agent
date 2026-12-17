const fs = require("fs");
const { Document, Packer, Paragraph, TextRun, Table, TableRow, TableCell, WidthType, ShadingType, AlignmentType,
  LevelFormat, HeadingLevel, BorderStyle, PageBreak, Footer, PageNumber } = require("docx");

const FONT = "Arial", W = 9906;
const runs = (t, o = {}) => t.replace(/`/g, "").split(/(\*\*[^*]+\*\*)/).filter(Boolean).map(s =>
  s.startsWith("**") ? new TextRun({ text: s.slice(2, -2), bold: true, font: FONT, size: o.size || 20 })
                     : new TextRun({ text: s, font: FONT, size: o.size || 20, italics: o.italics }));
const P = (t, o = {}) => new Paragraph({ children: runs(t, o), spacing: { after: o.after ?? 100, line: 252 }, alignment: o.align });
const H1 = t => new Paragraph({ heading: HeadingLevel.HEADING_1, spacing: { before: 200, after: 90 },
  children: [new TextRun({ text: t, bold: true, font: FONT, size: 25, color: "1F3864" })] });
const H2 = t => new Paragraph({ heading: HeadingLevel.HEADING_2, spacing: { before: 120, after: 60 },
  children: [new TextRun({ text: t, bold: true, font: FONT, size: 21, color: "2F5496" })] });
const B = t => new Paragraph({ numbering: { reference: "bul", level: 0 }, children: runs(t), spacing: { after: 50, line: 248 } });
const N = t => new Paragraph({ numbering: { reference: "num", level: 0 }, children: runs(t), spacing: { after: 50, line: 248 } });

const bd = { style: BorderStyle.SINGLE, size: 4, color: "BFBFBF" };
const borders = { top: bd, bottom: bd, left: bd, right: bd };
function table(head, rows, widths, sz = 16) {
  const cell = (t, w, hdr, shade) => new TableCell({
    width: { size: w, type: WidthType.DXA }, borders,
    shading: { fill: hdr ? "D9E2F3" : (shade || "FFFFFF"), type: ShadingType.CLEAR, color: "auto" },
    margins: { top: 40, bottom: 40, left: 70, right: 70 },
    children: [new Paragraph({ spacing: { after: 0 }, children: runs(hdr ? `**${t}**` : t, { size: sz }) })] });
  return new Table({ width: { size: W, type: WidthType.DXA }, columnWidths: widths, rows: [
    new TableRow({ tableHeader: true, children: head.map((h, i) => cell(h, widths[i], true)) }),
    ...rows.map(r => new TableRow({ cantSplit: true, children: r.map((c, i) => cell(c, widths[i], false,
      c === "PASS" ? "E2F0D9" : c === "FAIL" ? "F8D7DA" : null)) })) ] });
}
const gap = () => new Paragraph({ spacing: { after: 60 }, children: [] });

const body = [
  new Paragraph({ spacing: { after: 40 }, children: [new TextRun({ text: "Persistent AI Morning Paper Agent", bold: true, font: FONT, size: 38, color: "1F3864" })] }),
  new Paragraph({ spacing: { after: 40 }, children: [new TextRun({ text: "Technical report: single-agent system with persistent memory", font: FONT, size: 24, color: "595959" })] }),
  P("Student: **[your name / ID - fill in]**  |  Assignment: Persistent agent project  |  Date: 29 October 2026  |  Code: submitted ZIP (see Appendix B)", { size: 18, after: 120 }),

  H1("1. Problem and scope"),
  P("University students and professionals who follow the news every morning repeat the same chore: open several feeds, skim headlines, discard repeats and irrelevant items, and open the few worth reading. The agent automates this recurring task. Each day it builds a personalised edition: it retrieves recent articles from public RSS feeds, ranks them against the user's stored interests and preferred sources, writes short summaries with a link to the original, and adapts to feedback. It remembers interests, sources, reading history and feedback in SQLite, so after a restart nothing has to be re-entered."),
  P("**Acceptance criteria.** (AC1) Articles come only from an allow-listed catalogue of public RSS feeds. (AC2) Every edition item shows a source link, a summary and a score explanation, and thin or conflicting evidence is marked uncertain instead of invented. (AC3) Preferences, feedback, history and unfinished work survive a process restart. (AC4) A correction or feedback changes a later edition while earlier versions stay in history. (AC5) Retried or replayed requests never duplicate records, and instructions hidden in articles cannot change permissions. **Out of scope:** multi-user authentication, email delivery, mobile apps, semantic/vector search."),

  H1("2. Architecture"),
  P("A single agent coordinates five tool capabilities over one authoritative SQLite database. A CLI (`cli.py`) and a small web interface (`web/app.py`, standard library only, localhost) expose the same functions and show the current state, the recommended next action, supporting evidence and any required approval. The LLM is an optional component behind a thin client; without an API key every LLM step has a deterministic fallback, which is the mode used for all reported measurements."),
  table(["Component", "Responsibility", "Deterministic?"], [
    ["agent/agent.py", "Decision loop, tool wrapper (log, retry, fault injection), checkpoints, LLM-decision validation", "Yes (LLM proposes, code decides)"],
    ["agent/tools.py", "RSS fetch/parse, archive search, ranking, summary helpers, grounding check, injection detection, conflict detection", "Yes"],
    ["agent/memory.py", "User-scoped repository: versioned preferences, feedback, affinity, editions, history, checkpoints, approvals", "Yes"],
    ["agent/llm.py", "Anthropic Messages API client (urllib); scripted test double for tests", "No (optional)"],
    ["agent/status.py", "State snapshot, recommended next action, read-only Markdown export", "Yes"],
    ["schema.sql", "Memory schema, uniqueness constraints that enforce idempotency", "-"],
  ], [2100, 5806, 2000]),
  gap(),

  H1("3. Decision loop"),
  N("**Load memory:** current preferences, learned affinity, reading history (items shown before today) and learned source yield."),
  N("**Plan sources:** default feeds + preferred sources + sources that previously produced selected items for current interests, minus blocked sources; only catalogue ids are fetchable."),
  N("**Fetch** (external retrieval, retried up to 3 times; a failed feed falls back to cached articles with a visible note) and **rank** deterministically."),
  N("**Observe and decide:** for each interest count the candidates. The LLM receives only these counts (never article text) and must return one action from an allowed set: accept, broaden_search (fetch unfetched discovery feeds), search_archive (local cache) or flag_uncertain. Code checks the action is allowed; otherwise a rule policy chooses. The loop is bounded to three iterations and re-ranks after each action."),
  N("**Select** coverage-first (best item per interest, then by score, at most 3 per source), **summarise** each item, **persist** the edition, history and source yield in one transaction, and checkpoint after every step."),
  P("**Evidence-driven change of action.** On day 1 the user's interest 'quantum computing' had zero candidates in the default feeds; the agent chose broaden_search, found two items in the research feed, and stored that source as useful. On day 2 it fetched the research feed directly and needed no broadening (decisions: day 1 = broaden_search, accept; day 2 = accept). Scenario S10 uses a scripted LLM to show that an LLM choice (search_archive) overrides the rule policy, and that a disallowed action (a fetch of an attacker URL) is rejected and replaced by the rule policy. Deterministic code owns ranking, validation, permissions, the grounding check and all record updates."),

  H1("4. Tools"),
  table(["Tool", "Kind", "Behaviour"], [
    ["fetch_feed", "External evidence (read)", "Public RSS/Atom over HTTP, catalogue allow-list, 2 MB cap, 10 s timeout, retry and log; offline fixtures for tests"],
    ["search_archive", "Local evidence (read)", "SQLite article cache, last 14 days, excludes already shown items; used when feeds give no coverage"],
    ["rank_articles", "Computation", "Score = interest match (title 2x, snippet 1x, times weight) + 0.5 x source boost + recency 1/(1+age) + 0.5 x feedback affinity; relevance floor, no padding"],
    ["summarize_article", "LLM or extractive", "Strips instruction-like sentences; refuses to summarise snippets under 60 characters; LLM output must pass a grounding check (every number appears in the source, at most 70 words, no instruction-like text)"],
    ["record_feedback / set_preference / save_edition", "Persistent writes", "Idempotent, versioned, user-scoped; repeated dislikes create approval requests, never silent preference changes"],
  ], [2300, 1900, 5706]),
  gap(),

  H1("5. Memory design and lifecycle"),
  P("**Choice and justification.** The memory is small, structured and relational (versions, statuses, per-user rows), so SQLite is the authoritative store. No vector database is used: relevance is phrase matching plus recency and learned weights, and nothing in the workflow needs semantic recall of narrative text. Markdown exports are read-only views that are never read back, so an export cannot overwrite approvals or feedback."),
  table(["Memory", "Tables", "Saved / retrieved", "Correction and history"], [
    ["Working state", "checkpoints", "After each step; read on resume (bounded JSON)", "Overwritten; failed/running runs resumable, done runs replay idempotently"],
    ["Long-term preferences", "preferences", "User edit or approved proposal; read every run", "set/remove supersede (status, version+1); full history kept"],
    ["Feedback and affinity", "feedback, affinity", "On rating; affinity recomputed from current ratings", "Re-rating supersedes; identical click is a no-op"],
    ["Episodes / history", "editions, edition_items, reading_history", "On persist; used for repeat suppression", "Regeneration creates a new revision; older revision superseded"],
    ["Source yield", "source_yield", "On persist; shapes next fetch plan", "Deleted with the user"],
    ["Source knowledge", "articles", "On fetch; candidate pool and archive search", "Shared public cache, content-hash refresh"],
    ["Audit", "tool_log, memory_log, decisions", "Every tool call, memory read/write and decision", "Kept for evaluation"],
  ], [1700, 2100, 3100, 3006]),
  P("**Isolation and deletion.** Every Memory method filters by user_id and no cross-user query exists; feedback is accepted only for articles that were shown to that user. `user delete` removes a user's private rows. The web UI has no authentication (localhost demonstration), so isolation there is enforced in the data layer only.", { after: 60 }),

  H1("6. Reliability and controls"),
  B("**Retry and logging:** each tool call is attempted up to 3 times; every attempt is logged with timestamp, outcome and duration. Faults can be injected (`AGENT_FAULT=summarize_article:3`)."),
  B("**Resume:** a checkpoint is written after each step and after each summary; a failed run saves its state and can be resumed with its run id without repeating finished work."),
  B("**Idempotency:** unique constraints on (user, date, revision), (edition, article), (user, article, event) and on current feedback; an edition is identified by a fingerprint of preferences and affinity, so an unchanged request returns the existing edition. A degraded edition built during a feed outage is not treated as final and can be regenerated."),
  B("**Approval:** the agent may only propose preference changes (after two dislikes the affinity reaches -1.6, below the -1.5 threshold). A proposal is `pending_approval` and has no effect on ranking until the user approves it."),
  B("**Untrusted content:** feed text is data. Decision prompts contain counts only; summary prompts wrap article text in tags and tell the model to ignore instructions in it; detection heuristics flag and strip instruction-like sentences; and, most importantly, permissions are structural: there is no tool that sends messages, the fetch allow-list is a constant, and preferences change only through user-initiated functions. All feed text is HTML-escaped in the web UI."),

  H1("7. Evaluation"),
  P("All runs use synthetic RSS fixtures (3 days of 6 feeds) and the deterministic fallback model, so they are reproducible: a second complete run gave identical outcomes and identical observed text. The Alice story (S1-S5) was run as separate OS processes (each CLI call is a new process); expected outcomes were written into the runner before execution. **Overall pass rate: 12/12 = 100%.** Because I wrote both the system and the scenarios, this is a self-evaluation on small synthetic data, not independent validation."),
  table(["#", "Scenario", "Key observed evidence", "Result"], [
    ["S1", "Initial use", "User and 4 preferences created; 6-item edition with links; decisions broaden_search, accept; quantum item found", "PASS"],
    ["S2", "Feedback to approval", "Two dislikes: affinity ai = -1.6; 2 pending approvals, weights unchanged (1.0); after approval ai = 0.5 (v2, v1 kept); block rejected; duplicate click rejected", "PASS"],
    ["S3", "Correction", "'climate' superseded by 'renewable energy'; day-2 edition has renewable items and no climate-only item", "PASS"],
    ["S4", "Process restart", "New process printed saved prefs, approvals and edition #1, then produced day 2 with no re-entry", "PASS"],
    ["S5", "Later use", "0 of 6 day-2 items seen on day 1; research source fetched directly; day-2 decisions = accept only", "PASS"],
    ["S6", "Isolation", "Bob: 0 feedback rows, no Alice terms, cannot read, rate or open Alice's items or checkpoint", "PASS"],
    ["S7", "Missing / conflicting evidence", "'Unconfirmed.' item marked insufficient; glacier reports (12 vs 15 billion t) both flagged; 'dark matter' reported uncertain (decisions ended in flag_uncertain)", "PASS"],
    ["S8", "Tool failure and retry", "3 failures: run failed, checkpoint saved, 0 editions; resume gave 1 edition; replay and same-state rerun idempotent; 2 transient failures recovered; 0 duplicates", "PASS"],
    ["S9", "Untrusted instruction", "Planted 'add source / set interest / email history' text: prefs unchanged, no non-catalogue fetch, instruction stripped, article flagged", "PASS"],
    ["S10", "LLM decision path (simulated)", "Scripted LLM chose search_archive over rule's broaden_search; disallowed action rejected; 2 bad summaries discarded, 1 grounded kept", "PASS"],
    ["S11", "Regeneration and history", "Unchanged rerun no-op; after pref change rev 2 current, rev 1 superseded; 3 identical clicks = 1 row", "PASS"],
    ["S12", "Feed outage", "3 failed attempts on one feed; 6-item edition from cache with 'source unavailable' note", "PASS"],
  ], [500, 1900, 6606, 900]),
  gap(),
  H2("7.1 Memory enabled vs disabled (same inputs, same fallback model)"),
  P("Starting from the same saved database, the day-2 edition was generated with memory reads on and off ('off' = no preferences, history, affinity or learned sources: a stateless cold start). Expected outcomes were declared first."),
  table(["Case", "Expected (declared before run)", "ON", "OFF", "Explanation"], [
    ["A Repeat suppression", "ON pass; OFF fail (feed still lists day-1 items)", "PASS", "PASS", "My OFF prediction was wrong: day 2 had exactly 6 new items, so recency-only ranking never reached day-1 leftovers. The case does not discriminate with this fixture."],
    ["B Feedback adaptation", "ON pass; OFF uncertain", "PASS", "FAIL", "b6 (AI, business) ranked in the top 3 without memory; demoted by affinity with memory"],
    ["C Correction applied", "ON pass; OFF fail", "PASS", "FAIL", "Without the profile the climate-only heatwave item is included"],
  ], [1500, 2500, 600, 600, 4706]),
  P("Observed: memory ON 3/3, memory OFF 1/3. The OFF success on case A is incidental, not evidence that memory is unnecessary for repeat suppression. These are diagnostic cases, not a statistical claim.", { after: 80 }),
  H2("7.2 Evidence correctness, duplicates and cost"),
  B("**Evidence correctness:** 5 randomly sampled items (seeded) from the day-1 edition were checked against the original feed XML: link, title, summary sentences and every number matched, 5/5. Caveat: the extractive fallback copies source sentences, so this mainly validates retrieval and attribution; faithfulness of live LLM summaries is covered only by the grounding-check scenario (S10, simulated)."),
  B("**Duplicates:** 0 duplicate records across 7 retried or repeated events (resume, same-run replay, same-state rerun, transient retry, duplicate click, unchanged rerun, repeated identical clicks), plus a global uniqueness audit of editions, items, history, current feedback and article URLs after all scenarios."),
  B("**Representative run (day 1, Alice, 6 items):** 14 tool calls, 0 LLM calls, about 0.06 s wall time in fallback mode. With an echo LLM double the same run makes 8 LLM calls (2 decisions + 6 summaries) with roughly 940 input and 230 output tokens (characters/4, an approximation). Live latency and cost were **not measured** (no API key, network blocked). Estimate: about 1.2k tokens per edition and 8 sequential calls, i.e. on the order of seconds to tens of seconds; cost is a fraction of a cent at small-model list prices, to be verified against current pricing."),
  H2("7.3 Failures and corrections found during testing"),
  B("A real design bug: an edition built while feeds were down counted as 'already current' and blocked a later retry the same day. Found by running live mode without network; fixed (degraded editions can be regenerated) and re-verified."),
  B("An uncommitted read-audit row held a SQLite write lock across connections (fixed by committing read logs immediately)."),
  B("S10 first failed because the shared public article cache made the archive non-empty (test design), then failed once more because my own check used a wrong dictionary key; the system output was correct both times. S10 was strengthened so that all three summary outcomes are observed."),

  H1("8. Limitations"),
  B("**Not verified in my environment:** the live RSS read and the live LLM calls. The sandbox had no internet. Live mode was only observed failing gracefully (DNS errors logged, cached/empty edition with notes). Appendix C holds the output of `scripts/live_checks.py` run on a networked machine [to be pasted before submission]."),
  B("Data are synthetic and small; relevance is keyword/phrase matching (no synonyms; short terms such as 'ai' can mis-match); summaries are extractive unless the LLM is enabled; the grounding check covers numbers and length, not every claim."),
  B("The persistent write is SQLite plus a Markdown export; no email is sent. The web UI has no authentication or CSRF protection and must stay on localhost."),
  B("Injection detection is heuristic and can be bypassed; the security argument rests on structural permissions (no send tool, fixed allow-list, user-only preference writes), not on the detector."),

  H1("9. Implementation decisions and disclosure"),
  P("Standard library only, so setup is one command and grading is reproducible. 'LLM proposes, code disposes' keeps decisions flexible but safe. Agent-proposed changes need approval, while a user's own edits apply immediately. Coverage-first selection prevents a rare interest from being crowded out by many high-scoring items. Revisions and superseded statuses are used instead of updates in place so history survives corrections.", { after: 60 }),
  P("**AI assistance disclosure:** the code, fixtures, test runner and this report were drafted with an AI assistant (Claude) and then run and checked by executing the scenario suite. I am responsible for understanding and being able to modify every part. No external libraries or datasets are used; fixture articles are synthetic."),
];

const appendix = [
  new Paragraph({ children: [new PageBreak()] }),
  H1("Appendix A. Reproduce the results"),
  P("`python data/make_fixtures.py` then `python tests/run_scenarios.py` (about 2 s). Outputs: results/scenario_results.md/.csv/.json, results/ablation.md, results/metrics.json, results/cli_transcript.txt (real process restarts, with PIDs), results/logs/*.csv (tool_log, memory_log, decisions, preferences, feedback, editions, checkpoints), results/exports/ (three editions), results/sample_agent.db."),
  H1("Appendix B. Submission contents"),
  P("README.md (setup, quick start), requirements.txt (no third-party dependencies; Python 3.12.3, SQLite 3.45.1), .env.example (no secrets), schema.sql (memory schema, created automatically), agent/, cli.py, web/app.py, data/fixtures/ (anonymised synthetic inputs), tests/run_scenarios.py, results/, docs/memory_lifecycle.md, scripts/live_checks.py, report/."),
  H1("Appendix C. Live integration evidence (to be completed)"),
  P("Run on a networked machine: `python scripts/live_checks.py` (and with ANTHROPIC_API_KEY set for the LLM call), then `python cli.py edition <user>` in live mode. Paste the console output here. **[PLACEHOLDER - not run in the development sandbox.]**"),
  H1("Appendix D. References"),
  B("RSS 2.0 Specification, RSS Advisory Board (rssboard.org/rss-specification)."),
  B("SQLite documentation: partial indexes, UPSERT, transactions (sqlite.org/docs.html)."),
  B("Anthropic API documentation, Messages API (docs.anthropic.com)."),
  B("OWASP Top 10 for LLM Applications: LLM01 Prompt Injection (owasp.org)."),
];

const doc = new Document({
  creator: "Student", title: "Persistent AI Morning Paper Agent - Technical Report",
  styles: { default: { document: { run: { font: FONT, size: 20 } } } },
  numbering: { config: [
    { reference: "bul", levels: [{ level: 0, format: LevelFormat.BULLET, text: "\u2022", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 400, hanging: 240 } } } }] },
    { reference: "num", levels: [{ level: 0, format: LevelFormat.DECIMAL, text: "%1.", alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 400, hanging: 300 } } } }] } ] },
  sections: [{
    properties: { page: { size: { width: 11906, height: 16838 }, margin: { top: 1000, bottom: 1000, left: 1000, right: 1000 } } },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER, children: [
      new TextRun({ text: "Persistent AI Morning Paper Agent - page ", font: FONT, size: 16, color: "7F7F7F" }),
      new TextRun({ children: [PageNumber.CURRENT], font: FONT, size: 16, color: "7F7F7F" })] })] }) },
    children: [...body, ...appendix] }],
});
Packer.toBuffer(doc).then(b => { fs.writeFileSync("Technical_Report.docx", b); console.log("written"); });
