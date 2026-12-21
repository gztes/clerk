"""The own-protocol brain: the model writes `ACTION: tool {json}` as plain text and
we parse it ourselves. Works with any model that can chat, tool support or not."""
from __future__ import annotations

import json
import re
from typing import Callable

from clerk.prompts import SYSTEM_PROMPT
from clerk.types import Step

Complete = Callable[[list[dict], str], "tuple[str, int, int]"]

PROTOCOL = """

How to act (strict): reply with exactly ONE line and nothing else:
ACTION: <tool_name> <json arguments>
Example: ACTION: search_ledger {"po": "PO-1001"}
Tools:
{tool_lines}
After each action you will get a line starting with RESULT:. When the decision is recorded, reply DONE."""

_ACTION_LINE = re.compile(r"^[ \t]*ACTION:[ \t]*([A-Za-z_][A-Za-z0-9_]*)", re.MULTILINE)
RETRY_NOTE = "Your last reply was not a valid action. Reply with exactly one line: ACTION: <tool_name> <json arguments>"


def parse_action(text: str) -> tuple[str, dict] | None:
    """Return (tool, args) from the first ACTION line of a reply, or None if it is not a valid action.

    Arguments must be a JSON object starting on the same line as the tool name (or absent, meaning {}).
    Anything else, such as `read_file(name=a)` or `read_file name=a.txt`, is a parse error rather than silently empty args.
    """
    text = text or ""
    m = _ACTION_LINE.search(text)
    if not m:
        return None
    rest = text[m.end():]
    first_line = rest.split("\n", 1)[0].strip()
    if not first_line:
        return m.group(1), {}
    if not first_line.startswith("{"):
        return None
    try:
        args, _ = json.JSONDecoder().raw_decode(rest[rest.index("{"):])
    except json.JSONDecodeError:
        return None
    return (m.group(1), args) if isinstance(args, dict) else None


def _flatten(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            out.append({"role": m["role"], "content": c})
            continue
        for b in c:
            if b["type"] == "tool_use":
                out.append({"role": "assistant", "content": f"ACTION: {b['name']} {json.dumps(b['input'], ensure_ascii=False)}"})
            elif b["type"] == "tool_result":
                out.append({"role": "user", "content": f"RESULT: {b['content']}"})
            elif b["type"] == "text":
                out.append({"role": m["role"], "content": b["text"]})
    return out


class TextBrain:
    def __init__(self, complete: Complete, name: str = "text", system: str = SYSTEM_PROMPT, retries: int = 1):
        self.complete, self.name, self.system, self.retries = complete, name, system, retries
        self._n = 0

    def next_step(self, messages: list[dict], tools: list[dict]) -> Step:
        lines = "\n".join(f"- {t['name']}: {t['description']} args: {list(t['input_schema'].get('properties', {}))}" for t in tools)
        system = self.system + PROTOCOL.replace("{tool_lines}", lines)
        convo = _flatten(messages)
        tin = tout = 0
        text = ""
        for _ in range(self.retries + 1):
            text, i, o = self.complete(convo, system)
            tin, tout = tin + i, tout + o
            parsed = parse_action(text)
            if parsed:
                self._n += 1
                return Step(kind="tool_call", tool_name=parsed[0], tool_args=parsed[1], tool_call_id=f"text_{self._n}", input_tokens=tin, output_tokens=tout)
            if text.strip().upper().startswith("DONE"):
                break
            convo = convo + [{"role": "assistant", "content": text}, {"role": "user", "content": RETRY_NOTE}]
        return Step(kind="final", text=text, input_tokens=tin, output_tokens=tout)
