# Persistent AI Morning Paper Agent

A single-agent system that builds a personalised daily news edition from public RSS feeds, ranks articles against the user's
interests, summarises them with source links, and adapts to feedback. All user state lives in SQLite and survives restarts.

* Python standard library only (no pip install). Tested: Python 3.12.3, SQLite 3.45.1.
* LLM is optional: with `ANTHROPIC_API_KEY` set the agent uses the LLM for (a) the coverage decision (validated by code)
  and (b) summaries (grounding-checked). Without a key it uses deterministic fallbacks. **The live LLM path was not run in the
  development sandbox**; it was exercised only through a scripted test double (scenario S10).

## Quick start (offline demo, no network, no key)
```bash
export AGENT_FEED_MODE=fixtures AGENT_FIXTURE_DAY=1 AGENT_DB=data/agent.db
python cli.py user create alice --name "Alice"
python cli.py pref set alice interest ai
python cli.py pref set alice interest "quantum computing"
python cli.py edition alice --date 2025-03-10      # day 1: agent notices zero quantum coverage -> broaden_search
python cli.py status alice --date 2025-03-10       # state, next action, evidence, approvals
python cli.py feedback alice <article_id> down     # rate; repeated dislikes create an approval request
python cli.py approvals alice ; python cli.py approve alice <pref_id> --yes
# restart the shell/process, then:
AGENT_FIXTURE_DAY=2 python cli.py edition alice --date 2025-03-11   # prefs/history reloaded from SQLite
python -m web.app                                   # web UI on http://127.0.0.1:8000
```
## Live use (your machine)
```bash
unset AGENT_FEED_MODE            # default = live RSS (catalogue in agent/config.py)
export ANTHROPIC_API_KEY=...     # optional
python scripts/live_checks.py    # verifies RSS reachability and the LLM call
python cli.py edition alice
```
## Reproduce the evaluation
```bash
python data/make_fixtures.py     # regenerates synthetic fixtures (already included)
python tests/run_scenarios.py    # 12 scenarios + memory ablation + metrics -> results/
```
## Layout
`agent/` (agent loop, tools, memory, llm, status) | `cli.py` | `web/app.py` | `schema.sql` | `data/fixtures/` (synthetic RSS)
| `tests/run_scenarios.py` | `results/` (scenario table, ablation, metrics, logs CSV, CLI transcript, sample DB, exports) | `docs/`
| `report/` (technical report) 

## Disclosure
Code, fixtures, tests and report were drafted with AI assistance (Claude). Fixture articles are synthetic; no real publisher text
is reproduced. Live feed URLs (BBC, arXiv, Hacker News RSS) are only fetched when you run in live mode.
Limitations: see report section 8 (no authentication, keyword ranking, live paths unverified in sandbox, synthetic data).
