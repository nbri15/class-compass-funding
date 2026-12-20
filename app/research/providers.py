"""Pluggable research providers. Configured per agent; no model is hardcoded.

Phase 1 uses "manual" only: the prompt is copied into the user's Claude subscription and the response
is pasted back. API providers are optional and inactive unless their API key env var is set AND the
agent's monthly spend limit is above zero. Provider output is always staged for review, never published.

NOTE: the HTTP API providers are written to the vendors' documented request shapes but have NOT been
exercised against live APIs in this build. Test each with a small spend limit before relying on it.
"""
import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import requests

from ..extensions import db
from ..models import ProviderUsage, utcnow


class ProviderUnavailable(Exception):
    pass


class SpendLimitReached(Exception):
    pass


@dataclass
class ProviderResult:
    text: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_gbp: Decimal = Decimal("0")
    awaiting_manual: bool = False


class BaseProvider:
    name = "base"
    env_key = None

    def __init__(self, agent):
        self.agent = agent
        self.config = agent.provider_config or {}
        self.model = agent.model

    def available(self):
        return True if self.env_key is None else bool(os.environ.get(self.env_key))

    def run(self, prompt, timeout):
        raise NotImplementedError

    def estimate_cost(self, in_tok, out_tok):
        # Prices are configured per agent (GBP per million tokens) so nothing is hardcoded.
        pin = Decimal(str(self.config.get("gbp_per_million_input", 0)))
        pout = Decimal(str(self.config.get("gbp_per_million_output", 0)))
        return (pin * in_tok + pout * out_tok) / Decimal(1_000_000)


class ManualProvider(BaseProvider):
    """Phase 1: produce the prompt; a human runs it in Claude and imports the answer."""
    name = "manual"

    def run(self, prompt, timeout):
        return ProviderResult(text=None, awaiting_manual=True)


class ScriptProvider(BaseProvider):
    """Ordinary Python research scripts registered in SCRIPTS (no AI)."""
    name = "script"

    def run(self, prompt, timeout):
        fn = SCRIPTS.get(self.config.get("script"))
        if fn is None:
            raise ProviderUnavailable(f"Unknown script {self.config.get('script')!r}")
        return ProviderResult(text=fn(self.agent, prompt))


class AnthropicProvider(BaseProvider):
    name = "anthropic"
    env_key = "ANTHROPIC_API_KEY"

    def run(self, prompt, timeout):
        if not self.model:
            raise ProviderUnavailable("Set a model name on the agent.")
        r = requests.post(
            self.config.get("endpoint", "https://api.anthropic.com/v1/messages"),
            headers={"x-api-key": os.environ[self.env_key], "anthropic-version": "2023-06-01",
                     "content-type": "application/json"},
            json={"model": self.model, "max_tokens": int(self.config.get("max_tokens", 8000)),
                  "messages": [{"role": "user", "content": prompt}]},
            timeout=timeout)
        r.raise_for_status()
        d = r.json()
        text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
        u = d.get("usage", {})
        i, o = u.get("input_tokens", 0), u.get("output_tokens", 0)
        return ProviderResult(text, i, o, self.estimate_cost(i, o))


class OpenAIProvider(BaseProvider):
    name = "openai"
    env_key = "OPENAI_API_KEY"

    def run(self, prompt, timeout):
        if not self.model:
            raise ProviderUnavailable("Set a model name on the agent.")
        r = requests.post(
            self.config.get("endpoint", "https://api.openai.com/v1/chat/completions"),
            headers={"Authorization": f"Bearer {os.environ[self.env_key]}"},
            json={"model": self.model, "messages": [{"role": "user", "content": prompt}]}, timeout=timeout)
        r.raise_for_status()
        d = r.json()
        u = d.get("usage", {})
        i, o = u.get("prompt_tokens", 0), u.get("completion_tokens", 0)
        return ProviderResult(d["choices"][0]["message"]["content"], i, o, self.estimate_cost(i, o))


class GeminiProvider(BaseProvider):
    name = "gemini"
    env_key = "GEMINI_API_KEY"

    def run(self, prompt, timeout):
        if not self.model:
            raise ProviderUnavailable("Set a model name on the agent.")
        base = self.config.get("endpoint", "https://generativelanguage.googleapis.com/v1beta")
        r = requests.post(f"{base}/models/{self.model}:generateContent",
                          headers={"x-goog-api-key": os.environ[self.env_key]},
                          json={"contents": [{"parts": [{"text": prompt}]}]}, timeout=timeout)
        r.raise_for_status()
        d = r.json()
        text = "".join(p.get("text", "") for c in d.get("candidates", [])[:1]
                       for p in c.get("content", {}).get("parts", []))
        u = d.get("usageMetadata", {})
        i, o = u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)
        return ProviderResult(text, i, o, self.estimate_cost(i, o))


class OllamaProvider(BaseProvider):
    """Local models via Ollama (or any compatible endpoint). No API key; cost 0."""
    name = "ollama"

    def available(self):
        return bool(self.config.get("endpoint") or os.environ.get("OLLAMA_ENDPOINT"))

    def run(self, prompt, timeout):
        endpoint = self.config.get("endpoint") or os.environ.get("OLLAMA_ENDPOINT")
        r = requests.post(f"{endpoint.rstrip('/')}/api/generate",
                          json={"model": self.model, "prompt": prompt, "stream": False}, timeout=timeout)
        r.raise_for_status()
        d = r.json()
        return ProviderResult(d.get("response", ""), d.get("prompt_eval_count", 0), d.get("eval_count", 0))


PROVIDERS = {p.name: p for p in (ManualProvider, ScriptProvider, AnthropicProvider, OpenAIProvider,
                                 GeminiProvider, OllamaProvider)}

SCRIPTS = {}  # name -> callable(agent, prompt) -> str (JSON text in the standard schema)


def register_script(name):
    def deco(fn):
        SCRIPTS[name] = fn
        return fn
    return deco


def get_provider(agent):
    cls = PROVIDERS.get(agent.provider)
    if cls is None:
        raise ProviderUnavailable(f"Unknown provider {agent.provider!r}")
    return cls(agent)


def month_spend(agent_id=None, provider=None):
    start = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = db.session.query(db.func.coalesce(db.func.sum(ProviderUsage.cost_gbp), 0)).filter(
        ProviderUsage.created_at >= start)
    if agent_id:
        q = q.filter(ProviderUsage.agent_id == agent_id)
    if provider:
        q = q.filter(ProviderUsage.provider == provider)
    return Decimal(str(q.scalar() or 0))


def check_spend_allowed(agent):
    """Paid providers need an explicit positive monthly limit; manual/script/ollama are free."""
    if agent.provider in ("manual", "script", "ollama"):
        return
    from ..models import Setting
    global_limit = Decimal(Setting.get("global_monthly_spend_limit_gbp", "0") or "0")
    agent_limit = Decimal(str(agent.monthly_spend_limit_gbp or 0))
    if agent_limit <= 0 or global_limit <= 0:
        raise SpendLimitReached("Spending limit is £0 — paid AI calls are disabled. Set limits in Settings.")
    if month_spend(agent.id) >= agent_limit:
        raise SpendLimitReached(f"Agent monthly limit £{agent_limit} reached.")
    if month_spend() >= global_limit:
        raise SpendLimitReached(f"Global monthly limit £{global_limit} reached.")


def record_usage(agent, task, result: ProviderResult):
    db.session.add(ProviderUsage(provider=agent.provider, model=agent.model, agent_id=agent.id,
                                 task_id=task.id if task else None, input_tokens=result.input_tokens,
                                 output_tokens=result.output_tokens, cost_gbp=result.cost_gbp,
                                 created_at=datetime.now()))
