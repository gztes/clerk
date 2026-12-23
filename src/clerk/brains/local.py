"""Local models through Ollama: native tool calling (LocalBrain) and a plain
chat completer the text-protocol brain can reuse (ollama_complete)."""
from __future__ import annotations

import json
import re
import time

import httpx

from clerk.prompts import SYSTEM_PROMPT
from clerk.types import Step

OLLAMA_URL = "http://localhost:11434"
ATTEMPTS = 3
RETRY_WAIT = 10  # seconds, time for the server to reload the model
_THINK = re.compile(r"<think>.*?</think>", re.DOTALL)


def _strip_think(text: str) -> str:
    return _THINK.sub("", text or "").strip()


def _to_ollama(messages: list[dict], system: str) -> list[dict]:
    out = [{"role": "system", "content": system}]
    names: dict[str, str] = {}
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
            continue
        for block in c:
            if block["type"] == "tool_use":
                names[block["id"]] = block["name"]
                out.append({"role": "assistant", "content": "", "tool_calls": [{"function": {"name": block["name"], "arguments": block["input"]}}]})
            elif block["type"] == "tool_result":
                out.append({"role": "tool", "tool_name": names.get(block["tool_use_id"], ""), "content": block["content"]})
            elif block["type"] == "text":
                out.append({"role": m["role"], "content": block["text"]})
    return out


def _tools_to_ollama(tools: list[dict]) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]


def _chat(payload: dict, base_url: str, timeout: float) -> dict:
    """Post one request. A 5xx means the server crashed (e.g. a GPU driver reset) and is reloading, so retry it."""
    for attempt in range(1, ATTEMPTS + 1):
        r = httpx.post(f"{base_url}/api/chat", json=payload, timeout=timeout)
        if r.status_code < 500 or attempt == ATTEMPTS:
            break
        time.sleep(RETRY_WAIT)
    r.raise_for_status()
    return r.json()


class LocalBrain:
    def __init__(self, model: str = "qwen3:8b", base_url: str = OLLAMA_URL, system: str = SYSTEM_PROMPT, think: bool = False, timeout: float = 600, num_ctx: int = 8192):
        self.model, self.base_url, self.system = model, base_url, system
        self.think, self.timeout, self.num_ctx = think, timeout, num_ctx
        self.name = model
        self._n = 0

    def next_step(self, messages: list[dict], tools: list[dict]) -> Step:
        data = _chat(
            {
                "model": self.model,
                "messages": _to_ollama(messages, self.system),
                "tools": _tools_to_ollama(tools),
                "stream": False,
                "think": self.think,
                "options": {"temperature": 0, "num_ctx": self.num_ctx},
            },
            self.base_url,
            self.timeout,
        )
        msg = data.get("message", {})
        tin, tout = data.get("prompt_eval_count", 0) or 0, data.get("eval_count", 0) or 0
        calls = msg.get("tool_calls") or []
        if calls:
            fn = calls[0]["function"]
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    pass  # leave as str; the loop reports it to the model
            self._n += 1
            return Step(kind="tool_call", tool_name=fn.get("name"), tool_args=args, tool_call_id=f"local_{self._n}", input_tokens=tin, output_tokens=tout)
        return Step(kind="final", text=_strip_think(msg.get("content", "")), input_tokens=tin, output_tokens=tout)


def ollama_complete(model: str = "qwen3:8b", base_url: str = OLLAMA_URL, think: bool = False, timeout: float = 600, num_ctx: int = 8192):
    """Return complete(messages, system) -> (text, input_tokens, output_tokens) for the text brain."""

    def complete(messages: list[dict], system: str) -> tuple[str, int, int]:
        data = _chat(
            {"model": model, "messages": [{"role": "system", "content": system}, *messages], "stream": False, "think": think, "options": {"temperature": 0, "num_ctx": num_ctx}},
            base_url,
            timeout,
        )
        return _strip_think(data.get("message", {}).get("content", "")), data.get("prompt_eval_count", 0) or 0, data.get("eval_count", 0) or 0

    return complete
