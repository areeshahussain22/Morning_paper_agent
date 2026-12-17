"""Settings. Secrets (API key) come ONLY from environment variables, never from code or files."""
import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Source catalogue = the ONLY feeds the agent may fetch (permission allow-list).
# `default` sources are fetched for everyone; `discovery` sources are fetched only when the agent
# decides coverage is too thin (broaden_search) or when it has learned from past yield that they help.
CATALOG = {
    "tech":      dict(name="Technology feed", url="http://feeds.bbci.co.uk/news/technology/rss.xml", tier="default"),
    "science":   dict(name="Science & environment feed", url="http://feeds.bbci.co.uk/news/science_and_environment/rss.xml", tier="default"),
    "business":  dict(name="Business feed", url="http://feeds.bbci.co.uk/news/business/rss.xml", tier="default"),
    "world":     dict(name="World feed", url="http://feeds.bbci.co.uk/news/world/rss.xml", tier="discovery"),
    "research":  dict(name="AI research feed (arXiv cs.AI)", url="http://export.arxiv.org/rss/cs.AI", tier="discovery"),
    "community": dict(name="Community feed (Hacker News)", url="https://hnrss.org/frontpage", tier="discovery"),
}


@dataclass
class Settings:
    db_path: str = str(ROOT / "data" / "agent.db")
    feed_mode: str = "live"          # "live" (real RSS over HTTP) | "fixtures" (offline synthetic RSS)
    fixture_day: int = 1
    memory_retrieval: bool = True    # False = ablation: the agent does not READ long-term memory
    api_key: str = ""
    model: str = "claude-haiku-5-5"
    edition_size: int = 6
    max_per_source: int = 3
    max_attempts: int = 3
    retry_backoff: float = 0.0
    window_days: int = 7
    fault: dict = field(default_factory=dict)   # {"tool_name": n_failures} simulated failures

    @classmethod
    def from_env(cls):
        fault = {}
        for part in filter(None, os.environ.get("AGENT_FAULT", "").split(",")):
            k, _, n = part.rpartition(":")
            fault[k] = int(n or 1)
        return cls(
            db_path=os.environ.get("AGENT_DB", str(ROOT / "data" / "agent.db")),
            feed_mode=os.environ.get("AGENT_FEED_MODE", "live"),
            fixture_day=int(os.environ.get("AGENT_FIXTURE_DAY", "1")),
            memory_retrieval=os.environ.get("MEMORY_RETRIEVAL", "on").lower() != "off",
            api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            model=os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"),
            retry_backoff=float(os.environ.get("AGENT_RETRY_BACKOFF", "1.0")),
            fault=fault,
        )
