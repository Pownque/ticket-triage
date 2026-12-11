"""Minimal OpenAI-compatible chat-completions client (stdlib only).

Provider-agnostic per PLAN.md section 10: defaults to the local engine, any
compatible endpoint configurable via config/llm.json or environment
overrides (TRIAGE_LLM_BASE_URL, TRIAGE_LLM_MODEL, TRIAGE_LLM_API_KEY,
TRIAGE_LLM_TEMPERATURE, TRIAGE_LLM_MAX_TOKENS, TRIAGE_LLM_TIMEOUT).
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request

CONFIG_PATH_DEFAULT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "llm.json")

DEFAULTS = {
    "base_url": "http://127.0.0.1:8080/v1",
    "model": "Qwen4-35B-A3B",
    "temperature": 0.2,
    "max_tokens": 2048,
    # The advise stage emits longer structured output than triage; give it
    # its own budget so a verbose step list cannot truncate the JSON.
    "advise_max_tokens": 4096,
    "timeout_s": 180,
    "retries": 2,
}

ENV_OVERRIDES = {
    "base_url": "TRIAGE_LLM_BASE_URL",
    "model": "TRIAGE_LLM_MODEL",
    "api_key": "TRIAGE_LLM_API_KEY",
    "temperature": "TRIAGE_LLM_TEMPERATURE",
    "max_tokens": "TRIAGE_LLM_MAX_TOKENS",
    "advise_max_tokens": "TRIAGE_LLM_ADVISE_MAX_TOKENS",
    "timeout_s": "TRIAGE_LLM_TIMEOUT",
}

_NUMERIC = {"temperature", "max_tokens", "advise_max_tokens", "timeout_s", "retries"}


class LLMError(RuntimeError):
    pass


def load_config(path=None):
    """Defaults <- config file <- environment. Env always wins."""
    cfg = dict(DEFAULTS)
    path = path or CONFIG_PATH_DEFAULT
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            file_cfg = json.load(f)
        if not isinstance(file_cfg, dict):
            raise ValueError(f"{path}: expected a JSON object")
        cfg.update(file_cfg)
    for key, env in ENV_OVERRIDES.items():
        v = os.environ.get(env)
        if v is None:
            continue
        if key in _NUMERIC:
            try:
                cfg[key] = float(v) if key == "temperature" else int(v)
            except ValueError:
                raise ValueError(f"{env}={v!r} is not a number") from None
        else:
            cfg[key] = v
    return cfg


def _headers(cfg):
    h = {"Content-Type": "application/json"}
    if cfg.get("api_key"):
        h["Authorization"] = f"Bearer {cfg['api_key']}"
    return h


def chat(messages, cfg, *, temperature=None, max_tokens=None):
    """One chat-completion call; returns the assistant content string.

    Retries transient failures (connection errors, timeouts, 5xx/429) with
    backoff; raises LLMError with an actionable message on final failure.
    """
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    payload = {
        "model": cfg.get("model"),
        "messages": messages,
        "temperature": cfg["temperature"] if temperature is None else temperature,
        "max_tokens": cfg["max_tokens"] if max_tokens is None else max_tokens,
        "stream": False,
    }
    attempts = max(1, int(cfg.get("retries", 2)) + 1)
    last = None
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(
                url, data=json.dumps(payload).encode("utf-8"),
                headers=_headers(cfg), method="POST")
            with urllib.request.urlopen(req, timeout=cfg["timeout_s"]) as resp:
                data = json.load(resp)
            choice = (data.get("choices") or [{}])[0]
            content = (choice.get("message") or {}).get("content")
            if content is None:
                raise LLMError(
                    "empty completion response: " + json.dumps(data)[:300])
            return content
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", "replace")[:300]
            except Exception:
                pass
            if e.code < 500 and e.code != 429:
                raise LLMError(f"engine HTTP {e.code}: {body}") from e
            last = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
        except LLMError as e:
            last = e
        if attempt < attempts - 1:
            time.sleep(1.5 * (attempt + 1))
    hint = ""
    if isinstance(last, (urllib.error.URLError, OSError, TimeoutError)):
        hint = (f" - cannot reach {cfg['base_url']}; if this is the local engine,"
                " start it via D:\\AI\\launch\\StartUp-*.bat")
    raise LLMError(f"chat completion failed after {attempts} attempt(s): {last}{hint}")


def probe(cfg):
    """GET /models - used by `triage.py engine-check`."""
    url = cfg["base_url"].rstrip("/") + "/models"
    req = urllib.request.Request(url, headers=_headers(cfg))
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        raise LLMError(f"engine HTTP {e.code} at {url}") from e
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LLMError(
            f"cannot reach engine at {cfg['base_url']}: {e}. "
            "Start it via D:\\AI\\launch\\StartUp-*.bat") from e