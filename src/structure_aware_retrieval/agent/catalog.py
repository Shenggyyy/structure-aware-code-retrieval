"""Selectable answer models and runtime API keys for the local agent.

By default keys come only from environment variables, as in the original design. Entering
a key in the browser is opt-in (``sacr workbench serve --allow-browser-keys``). Keys
entered that way live only in this server process's memory. They are never
written to the workspace, returned to the browser, or included in turn archives.
Environment variables remain a fallback so existing setups keep working.
"""

import hashlib
import json
import os
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener

from structure_aware_retrieval.qa.provider import _NoRedirect
from structure_aware_retrieval.workbench.generation import GENERATION_MODEL, PRICING

PROVIDERS = {
    "openai": {"label": "OpenAI", "env": ("OPENAI_API_KEY",)},
    "anthropic": {"label": "Anthropic", "env": ("ANTHROPIC_API_KEY",)},
}
MODEL_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}")
KEY = re.compile(r"[!-~]{8,512}")


def _price(source, input_rate, output_rate, as_of="2026-11-03"):
    return {
        "input_per_million": input_rate,
        "output_per_million": output_rate,
        "source_url": source,
        "as_of": as_of,
    }


_CLAUDE_PRICING = "https://platform.claude.com/docs/en/about-claude/pricing"
_OPENAI_PRICING = "https://developers.openai.com/api/docs/pricing"
# OpenAI standard-tier text prices (input, output per million tokens), read from the
# official page on 2026-12-14. Agent requests stay far below the 272K-token long-context
# tier, so the short-context rates apply. Dated snapshots use their base model's price.
OPENAI_PRICES = {
    "gpt-6.3-astra": (8.00, 40.00),
    "gpt-6.2-sol": (2.00, 10.00),
    "gpt-6.2-astra": (8.00, 40.00),
    "gpt-6.1-terra": (1.00, 5.00),
    "gpt-6.1-sol": (2.00, 10.00),
    "gpt-6-sol": (2.00, 10.00),
    "gpt-6-luna": (0.10, 0.50),
    "gpt-6-astra": (10.00, 50.00),
    "gpt-5.6-terra": (2.00, 12.00),
    "gpt-5.6-sol": (5.00, 30.00),
    "gpt-5.6-luna": (0.20, 1.20),
    "gpt-5.5-pro": (30.00, 180.00),
    "gpt-5.5": (5.00, 30.00),
    "gpt-5.4-pro": (30.00, 180.00),
    "gpt-5.4": (2.50, 15.00),
    "gpt-5.4-mini": (0.75, 4.50),
    "gpt-5.4-nano": (0.20, 1.25),
    "gpt-5.3-codex": (1.75, 14.00),
    "gpt-5.2-pro": (21.00, 168.00),
    "gpt-5.2": (1.75, 14.00),
    "gpt-5.1": (1.25, 10.00),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
}


def openai_price(model):
    base = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", model)
    rates = OPENAI_PRICES.get(base)
    return _price(_OPENAI_PRICING, *rates, as_of="2026-12-14") if rates else None


# Known list prices (uncached, per million tokens). Live-listed models without an entry
# here still run; their cost is reported as unknown rather than guessed.
BUILTIN = [
    ("openai", GENERATION_MODEL, "GPT-5.4 mini", PRICING),
    ("anthropic", "claude-opus-5-5", "Claude Opus 5.5", _price(_CLAUDE_PRICING, 4.0, 20.0)),
    ("anthropic", "claude-sonnet-5-5", "Claude Sonnet 5.5", _price(_CLAUDE_PRICING, 2.0, 10.0)),
    ("anthropic", "claude-haiku-5-5", "Claude Haiku 5.5", _price(_CLAUDE_PRICING, 0.10, 0.50)),
    ("anthropic", "claude-fable-5-2", "Claude Fable 5.2", _price(_CLAUDE_PRICING, 8.0, 40.0)),
    ("anthropic", "claude-opus-5", "Claude Opus 5", _price(_CLAUDE_PRICING, 5.0, 25.0)),
    ("anthropic", "claude-sonnet-5", "Claude Sonnet 5", _price(_CLAUDE_PRICING, 2.0, 10.0)),
    ("anthropic", "claude-opus-4-8", "Claude Opus 4.8", _price(_CLAUDE_PRICING, 5.0, 25.0)),
    ("anthropic", "claude-haiku-4-5", "Claude Haiku 4.5", _price(_CLAUDE_PRICING, 1.0, 5.0)),
]
# OpenAI's model list also contains non-chat models; keep only text generation families.
_OPENAI_CHAT = re.compile(r"(gpt-|o\d|chatgpt-)", re.I)
# Families without tool calls through the Responses API, which the agent uses.
# gpt-live is a voice model served over its own Live WebSocket API. Domain variants
# (-healthcare) are hidden too: the plain model of the same name covers code questions.
_OPENAI_SKIP = re.compile(
    r"audio|realtime|tts|transcribe|image|embedding|search|moderation|instruct|dall|whisper"
    r"|(?:^|-)live(?:-|$)|healthcare",
    re.I,
)

_lock = threading.Lock()
# Off unless the server is started with --allow-browser-keys.
browser_keys_enabled = False


def allow_browser_keys(enabled):
    """Set the opt-in at server start; turning it off forgets keys entered earlier."""
    global browser_keys_enabled
    browser_keys_enabled = bool(enabled)
    if not browser_keys_enabled:
        with _lock:
            _keys.clear()
            _live.clear()


_keys: dict[str, str] = {}
_live: dict[str, list[dict]] = {}


def _provider(name):
    if name not in PROVIDERS:
        raise ValueError("Unknown model provider")
    return name


def set_key(provider, value):
    """Store or clear (empty value) a provider key for this server process only."""
    provider = _provider(provider)
    if not browser_keys_enabled:
        raise PermissionError(
            "Entering API keys in the page is off. Restart with --allow-browser-keys "
            "or set the key as an environment variable."
        )
    if value in (None, ""):
        with _lock:
            _keys.pop(provider, None)
            _live.pop(provider, None)
        return key_status()
    if not isinstance(value, str) or not KEY.fullmatch(value.strip()):
        raise ValueError("API key must be 8 to 512 printable ASCII characters")
    with _lock:
        _keys[provider] = value.strip()
        _live.pop(provider, None)
    return key_status()


def api_key(provider):
    provider = _provider(provider)
    with _lock:
        if provider in _keys:
            return _keys[provider]
    for name in PROVIDERS[provider]["env"]:
        value = os.environ.get(name, "")
        if re.fullmatch(r"[!-~]+", value):
            return value
    return None


def key_status():
    rows = {}
    for provider, info in PROVIDERS.items():
        with _lock:
            entered = _keys.get(provider)
        env = next((n for n in info["env"] if re.fullmatch(r"[!-~]+", os.environ.get(n, ""))), None)
        value = entered or (os.environ[env] if env else None)
        rows[provider] = {
            "label": info["label"],
            "configured": bool(value),
            "source": "browser" if entered else "environment" if env else None,
            # Only the last four characters, enough to recognize which key is active.
            "hint": "…" + value[-4:] if value else None,
        }
    return rows


def find(model):
    """Return the catalog entry for a model ID, including live-listed models."""
    if not isinstance(model, str) or not MODEL_ID.fullmatch(model):
        raise ValueError("Invalid model ID")
    for entry in models():
        if entry["id"] == model:
            return entry
    raise ValueError("Choose a model from the model list")


def effort_options(provider, model):
    """Reasoning levels a model accepts; an empty list means the model takes none."""
    if provider == "anthropic":
        return (
            [] if model.startswith("claude-haiku-4") else ["low", "medium", "high", "xhigh", "max"]
        )
    if re.match(r"gpt-4(o|\.1)(-|$)", model):
        return []
    if re.match(r"gpt-[6-9]", model):  # gpt-6.x rejects "none" and adds "max".
        return ["low", "medium", "high", "xhigh", "max"]
    return ["none", "low", "medium", "high", "xhigh"]


def models():
    rows = _models()
    for row in rows:
        row["efforts"] = effort_options(row["provider"], row["id"])
    return rows


def _models():
    rows = [
        {"provider": p, "id": m, "label": label, "pricing": price, "live": False}
        for p, m, label, price in BUILTIN
    ]
    known = {row["id"] for row in rows}
    with _lock:
        live = {p: list(v) for p, v in _live.items()}
    for provider in PROVIDERS:
        for entry in live.get(provider, []):
            if entry["id"] in known:
                next(r for r in rows if r["id"] == entry["id"])["live"] = True
            else:
                known.add(entry["id"])
                price = openai_price(entry["id"]) if provider == "openai" else None
                rows.append(entry | {"provider": provider, "pricing": price, "live": True})
    return rows


_auto = set()


def refresh_once(timeout=15):
    """List live models once per provider and key, so the page shows them without a click."""

    def tag(provider):  # A digest, so this set never holds a second copy of the key.
        return provider + ":" + hashlib.sha256(api_key(provider).encode()).hexdigest()

    pending = {p for p in PROVIDERS if api_key(p) and tag(p) not in _auto}
    if not pending:
        return {}
    result = refresh(timeout)
    for provider in pending:
        if provider not in result["errors"]:
            _auto.add(tag(provider))
    return result["errors"]


def refresh(timeout=15):
    """Ask each configured provider which models this key can use. Errors stay per provider."""
    errors = {}
    for provider in PROVIDERS:
        key = api_key(provider)
        if not key:
            continue
        try:
            lister = _list_openai if provider == "openai" else _list_claude
            found = lister(key, timeout)
        except Exception as exc:  # Report a sanitized reason; never the key or response body.
            errors[provider] = str(exc) if isinstance(exc, ValueError) else "Request failed"
            continue
        with _lock:
            _live[provider] = found
    return {"models": models(), "keys": key_status(), "errors": errors}


def _list_openai(key, timeout):
    request = Request(
        "https://api.openai.com/v1/models",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json"},
    )
    try:
        with build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            data = json.loads(response.read(2_000_000))
    except HTTPError as error:
        error.close()
        raise ValueError(f"OpenAI rejected the key or request (HTTP {error.code})") from None
    except (URLError, OSError, ValueError):
        raise ValueError("Cannot reach OpenAI") from None
    ids = sorted(
        {
            item["id"]
            for item in data.get("data", [])
            if isinstance(item, dict)
            and isinstance(item.get("id"), str)
            and MODEL_ID.fullmatch(item["id"])
            and _OPENAI_CHAT.match(item["id"])
            and not _OPENAI_SKIP.search(item["id"])
        },
        reverse=True,
    )
    return [{"id": i, "label": i} for i in ids]


def _list_claude(key, timeout):
    import anthropic

    client = anthropic.Anthropic(api_key=key, timeout=timeout, max_retries=0)
    try:
        return [
            {"id": m.id, "label": m.display_name or m.id}
            for m in client.models.list()
            if MODEL_ID.fullmatch(m.id)
        ]
    except anthropic.AuthenticationError:
        raise ValueError("Anthropic rejected the key") from None
    except anthropic.APIStatusError as error:
        raise ValueError(f"Anthropic request failed (HTTP {error.status_code})") from None
    except anthropic.APIConnectionError:
        raise ValueError("Cannot reach Anthropic") from None
