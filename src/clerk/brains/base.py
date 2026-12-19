"""The Brain interface and the canonical message format.

Messages are Anthropic-style dicts. Each brain translates them to its own API:
  {"role": "user", "content": "text"}
  {"role": "assistant", "content": [{"type": "tool_use", "id", "name", "input"}]}
  {"role": "user", "content": [{"type": "tool_result", "tool_use_id", "content"}]}
  {"role": "assistant", "content": "plain text"}
"""
from __future__ import annotations

from typing import Protocol

from clerk.types import Step


class Brain(Protocol):
    name: str

    def next_step(self, messages: list[dict], tools: list[dict]) -> Step: ...
