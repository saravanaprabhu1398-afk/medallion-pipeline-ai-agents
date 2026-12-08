"""One way to call an LLM: structured JSON out, cached, costed, logged.

Provider is chosen by the model name (env AGENT_MODEL):
  claude-opus-5-5 (default), claude-sonnet-5-5, ...   -> Anthropic API
  ollama/qwen2.5:14b, ollama/<any local model>        -> local Ollama server (free)
The model name is part of every cache key, so answers from different models never mix.

Modes (set per pipeline run):
  live   - call the model for anything not already cached
  cache  - only use cached answers; a miss raises CacheMiss (no network, no cost)
"""
import hashlib
import json
import logging
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

from pipeline.db import now

log = logging.getLogger("agents")

MODEL = os.getenv("AGENT_MODEL", "claude-opus-5-5")
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://localhost:11434")


def model_slug(model: str | None = None) -> str:
    """File-name-safe model id, e.g. ollama/qwen2.5:14b -> ollama_qwen2.5-14b."""
    return (model or MODEL).replace("/", "_").replace(":", "-")
# USD per million tokens: input, output, cache read, cache write (5-minute).
PRICES = {
    "claude-opus-5-5":   (4.00, 20.00, 0.20, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5":  (0.10, 0.50, 0.01, 0.125),
}


class CacheMiss(Exception):
    pass


class AgentError(Exception):
    pass


def cache_key(*parts) -> str:
    return hashlib.sha256("\x1f".join(json.dumps(p, sort_keys=True) for p in parts).encode()).hexdigest()


# The response cache is a JSONL file in the repo, not a warehouse table: it survives
# `--fresh` rebuilds and ships with the code, so a reviewer gets the agents' answers with
# no API key. Append-only; on a repeated key the last line wins.
CACHE_PATH = Path(os.getenv("LLM_CACHE_PATH", Path(__file__).resolve().parent.parent
                            / "cache" / "llm_cache.jsonl"))
_cache: dict | None = None


def _load_cache() -> dict:
    global _cache
    if _cache is None:
        _cache = {}
        if CACHE_PATH.exists():
            for line in CACHE_PATH.read_text().splitlines():
                if line.strip():
                    rec = json.loads(line)
                    _cache[rec["cache_key"]] = rec["response"]
    return _cache


def cache_get(con, key):
    return _load_cache().get(key)


def cache_put(con, key, agent, model, prompt_version, response):
    _load_cache()[key] = response
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with CACHE_PATH.open("a") as f:
        f.write(json.dumps({"cache_key": key, "agent": agent, "model": model,
                            "prompt_version": prompt_version, "response": response,
                            "created_at": now().isoformat()}, ensure_ascii=False) + "\n")


def _log_call(con, run_id, agent, model, version, key, hit, usage=None, ms=0, cost=0.0,
              status="ok"):
    u = usage or {}
    con.execute("INSERT INTO meta.agent_calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [run_id, agent, model, version, key, hit, u.get("input", 0), u.get("output", 0),
                 u.get("cache_read", 0), ms, cost, status, now()])


def call_json(con, run_id: str, *, agent: str, prompt_version: str, system: str, user: str,
              schema: dict, mode: str, model: str = MODEL, effort: str = "medium",
              max_tokens: int = 16000, use_cache: bool = True) -> dict:
    """Send one request and return the parsed JSON object.

    The system prompt is marked cacheable (identical across batches), the output is
    constrained by a JSON schema, and a refusal or truncation raises instead of
    returning half an answer."""
    key = cache_key(agent, prompt_version, model, system, user, schema)
    if use_cache and (hit := cache_get(con, key)) is not None:
        _log_call(con, run_id, agent, model, prompt_version, key, True)
        return hit
    if mode != "live":
        raise CacheMiss(f"{agent}: no cached answer and mode={mode}")

    t0 = time.perf_counter()
    try:
        if model.startswith("ollama/"):
            text, usage, ms, cost, stop = _call_ollama(model.removeprefix("ollama/"), system,
                                                       user, schema, max_tokens)
        else:
            text, usage, ms, cost, stop = _call_anthropic(agent, model, system, user, schema,
                                                          effort, max_tokens)
    except Exception as exc:  # timeouts, connection and API errors still count as calls
        _log_call(con, run_id, agent, model, prompt_version, key, False,
                  ms=int((time.perf_counter() - t0) * 1000), status=f"error: {type(exc).__name__}")
        raise

    if stop in ("refusal", "max_tokens"):
        _log_call(con, run_id, agent, model, prompt_version, key, False, usage, ms, cost, stop)
        raise AgentError(f"{agent}: stop_reason={stop}")
    try:
        data = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        _log_call(con, run_id, agent, model, prompt_version, key, False, usage, ms, cost,
                  "invalid_json")
        raise AgentError(f"{agent}: response was not valid JSON") from exc

    _log_call(con, run_id, agent, model, prompt_version, key, False, usage, ms, cost)
    log.info("%s: %s in=%d out=%d cache_read=%d %.1fs $%.4f", agent, model, usage["input"],
             usage["output"], usage["cache_read"], ms / 1000, cost)
    if use_cache:
        cache_put(con, key, agent, model, prompt_version, data)
    return data


def _call_anthropic(agent, model, system, user, schema, effort, max_tokens):
    import anthropic  # imported here: cache-only runs need no SDK credentials
    client = anthropic.Anthropic()
    request = dict(
        model=model, max_tokens=max_tokens,
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
    )
    t0 = time.perf_counter()
    resp = client.messages.create(**request)
    ms = int((time.perf_counter() - t0) * 1000)

    usage = {"input": resp.usage.input_tokens, "output": resp.usage.output_tokens,
             "cache_read": getattr(resp.usage, "cache_read_input_tokens", 0) or 0,
             "cache_write": getattr(resp.usage, "cache_creation_input_tokens", 0) or 0}
    p_in, p_out, p_read, p_write = PRICES.get(model, PRICES["claude-opus-5-5"])
    cost = (usage["input"] * p_in + usage["output"] * p_out + usage["cache_read"] * p_read
            + usage["cache_write"] * p_write) / 1e6

    text = next((b.text for b in resp.content if b.type == "text"), None)
    return text, usage, ms, cost, resp.stop_reason


def _call_ollama(model, system, user, schema, max_tokens):
    """Local model through Ollama's /api/chat. `format` takes the same JSON schema, so the
    output is constrained the same way. Temperature 0 for repeatable answers. Cost is $0."""
    body = json.dumps({
        "model": model, "stream": False, "format": schema,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "options": {"temperature": 0, "num_ctx": 8192, "num_predict": max_tokens},
    }).encode()
    req = urllib.request.Request(f"{OLLAMA_HOST}/api/chat", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=int(os.getenv("OLLAMA_TIMEOUT", 1800))) as r:
            resp = json.load(r)
    except urllib.error.URLError as exc:
        raise AgentError(f"Ollama not reachable at {OLLAMA_HOST} ({exc}); is `ollama serve` "
                         f"running and `ollama pull {model}` done?") from exc
    ms = int((time.perf_counter() - t0) * 1000)
    usage = {"input": resp.get("prompt_eval_count", 0), "output": resp.get("eval_count", 0),
             "cache_read": 0}
    stop = "max_tokens" if resp.get("done_reason") == "length" else "end_turn"
    return resp["message"]["content"], usage, ms, 0.0, stop
