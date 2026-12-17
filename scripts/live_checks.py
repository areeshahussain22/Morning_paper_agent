#!/usr/bin/env python3
"""Run on a machine WITH internet (and optionally ANTHROPIC_API_KEY). These two checks were NOT run in the
development sandbox (network blocked); they are the live-integration evidence you should capture yourself.
  python scripts/live_checks.py
"""
import os
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.config import CATALOG, Settings
from agent.llm import LLM
from agent.tools import fetch_feed

s = Settings(feed_mode="live")
print("== live RSS read ==")
for sid in CATALOG:
    try:
        items = fetch_feed(sid, s)
        print(f"{sid:<10} OK  {len(items):>3} items; first: {items[0]['title'][:70] if items else '-'}")
    except Exception as e:                                   # noqa: BLE001
        print(f"{sid:<10} FAIL {type(e).__name__}: {e}")
print("== live LLM call ==")
key = os.environ.get("ANTHROPIC_API_KEY", "")
if not key:
    print("ANTHROPIC_API_KEY not set - skipped (agent will use deterministic fallback)")
else:
    llm = LLM(key, os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"))
    print(llm.complete("Reply with JSON only.", '{"action":"accept"} - repeat this JSON exactly', 30), f"({llm.latency:.2f}s)")
