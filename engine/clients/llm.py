"""Claude client. Live when ANTHROPIC_API_KEY is set; otherwise returns None and the caller uses its
template (mock) path. Every call is logged with a prompt identifier and version for the provenance record."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time

from .. import config
from ..db import log_api

log = logging.getLogger("studio.llm")

PROMPTS = {
    # prompt_id: version. The version is stamped on every asset's provenance record.
    "skills.cluster": "1.2",
    "design.blueprint": "1.1",
    "build.module": "2.0",
    "build.assessment": "1.4",
    "improve.proposal": "1.0",
    "tutor.answer": "1.3",
}

GROUNDING_RULE = (
    "Use ONLY the source pack provided. Do not use outside knowledge for factual claims. "
    "Cite the source item id in square brackets after each claim, for example [SRC-EXAM]. "
    "US English. Never use em dashes; use hyphens, colons or commas."
)


def available(program_id=None) -> bool:
    from .. import demo

    return config.LLM_LIVE and not demo.is_demo(program_id)


def model_name() -> str:
    return config.ANTHROPIC_MODEL if config.LLM_LIVE else "template-mock"


def pack_of(program_id) -> str:
    """The methodology profile and prompt pack version a Program is pinned to; part of the stored-answer hash."""
    if not program_id:
        return ""
    try:
        from .. import methodology

        d = methodology.for_pid(program_id)
        return f"{d['key']}@{d['_version']}|{d['prompt_pack']['key']}@{d['prompt_pack']['version']}"
    except Exception:
        return ""


def cache_key(prompt_id: str, system: str, user: str, max_tokens: int, want_json: bool, pack: str = "") -> str:
    raw = json.dumps([prompt_id, PROMPTS.get(prompt_id, "1.0"), config.ANTHROPIC_MODEL, system, user, max_tokens, want_json, GROUNDING_RULE, pack])
    return hashlib.sha256(raw.encode()).hexdigest()


def _parse(text: str, want_json: bool):
    if not want_json:
        return text
    m = re.search(r"[\[{].*[\]}]", text, re.S)
    try:
        return json.loads(m.group(0)) if m else None
    except Exception:
        return None


def complete(prompt_id: str, system: str, user: str, program_id=None, max_tokens=2500, want_json=False, regenerate=False):
    """Same input, same output: temperature 0, and every answer is stored under a hash of its full input (prompt id
    and version, model, system, user text). A repeat call returns the stored answer. regenerate=True asks the model
    again and replaces the stored answer; it is used only when a person asks for a new draft."""
    from .. import demo

    if not config.LLM_LIVE or demo.is_demo(program_id):
        return None
    from ..db import LlmCache, session

    key = cache_key(prompt_id, system, user, max_tokens, want_json, pack_of(program_id))
    if not regenerate:
        with session() as s:
            hit = s.get(LlmCache, key)
            if hit is not None:
                log_api(program_id, "claude", "cache", "GET", "llm_cache", f"{prompt_id} v{PROMPTS.get(prompt_id, '1.0')}", 200, 0)
                return _parse(hit.text, want_json)
    import anthropic

    cl = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, timeout=config.LLM_TIMEOUT_SECONDS, max_retries=3)  # retries 429/5xx with backoff
    t0 = time.time()
    sys = system + "\n\n" + GROUNDING_RULE
    if want_json:
        sys += "\nReturn only valid JSON, no prose before or after."
    args = {"model": config.ANTHROPIC_MODEL, "max_tokens": max_tokens, "system": sys, "messages": [{"role": "user", "content": user}]}
    try:
        msg = cl.messages.create(temperature=0, **args)
    except TypeError:  # SDK or model without a temperature setting: the answer cache still keeps output stable
        msg = cl.messages.create(**args)
    text = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    if getattr(msg, "stop_reason", "") == "max_tokens":
        log.warning("Claude answer for %s hit the token limit (%s)", prompt_id, max_tokens)
    log_api(program_id, "claude", "live", "POST", "/v1/messages", f"{prompt_id} v{PROMPTS.get(prompt_id, '1.0')}", 200, int((time.time() - t0) * 1000))
    text = text.replace("\u2014", " - ")
    out = _parse(text, want_json)
    if out is not None:  # never store a failed parse
        with session() as s:
            row = s.get(LlmCache, key) or LlmCache(key=key)
            row.prompt_id, row.model, row.text = prompt_id, config.ANTHROPIC_MODEL, text
            s.merge(row)
    return out
