"""Thin LLM client (Anthropic Messages API over stdlib urllib: no third-party dependency).

If no ANTHROPIC_API_KEY is present, `available` is False and the agent uses deterministic fallbacks
(rule-based decisions, extractive summaries). ScriptedLLM is a test double used ONLY by the test-suite
to exercise the LLM code path (decision validation, grounding check) without network access.
"""
import json
import time
import urllib.request


class LLM:
    def __init__(self, api_key="", model="claude-haiku-5-5"):
        self.api_key, self.model = api_key, model
        self.calls = 0
        self.in_chars = 0
        self.out_chars = 0
        self.latency = 0.0

    @property
    def available(self):
        return bool(self.api_key)

    def complete(self, system, user, max_tokens=300):
        t0 = time.time()
        body = json.dumps({"model": self.model, "max_tokens": max_tokens, "system": system,
                           "messages": [{"role": "user", "content": user}]}).encode()
        req = urllib.request.Request(
            "https://api.anthropic.com/v1/messages", data=body, method="POST",
            headers={"content-type": "application/json", "x-api-key": self.api_key,
                     "anthropic-version": "2023-06-01"})
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        self._account(system + user, text, t0)
        return text

    def _account(self, prompt, out, t0):
        self.calls += 1
        self.in_chars += len(prompt)
        self.out_chars += len(out)
        self.latency += time.time() - t0


class ScriptedLLM(LLM):
    """Test double: returns queued replies in order (a reply may be an Exception to raise)."""
    def __init__(self, replies):
        super().__init__(api_key="test", model="scripted")
        self.replies = list(replies)
        self.prompts = []

    def complete(self, system, user, max_tokens=300):
        t0 = time.time()
        self.prompts.append((system, user))
        r = self.replies.pop(0) if self.replies else "{}"
        if isinstance(r, Exception):
            raise r
        self._account(system + user, r, t0)
        return r
