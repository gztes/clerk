"""The agent loop: ask the brain for a step, run the tool, feed the result back,
stop when the document has a decision or the step limit is hit."""
from __future__ import annotations

from clerk.brains.base import Brain
from clerk.prompts import NUDGE
from clerk.screen import ScreenError
from clerk.tools import TOOL_SCHEMAS, Tools
from clerk.types import RunResult


def run_document(doc: str, brain: Brain, tools: Tools, max_steps: int = 12) -> RunResult:
    schemas = getattr(brain, "tool_schemas", TOOL_SCHEMAS)
    messages: list[dict] = [{"role": "user", "content": f"Process {doc}"}]
    steps = tin = tout = 0
    while steps < max_steps:
        try:
            step = brain.next_step(messages, schemas)
        except Exception as exc:  # network, rate limit, bad response: report, do not crash an eval
            return RunResult(doc, tools.decisions.get(doc), steps, False, tin, tout, error=f"{type(exc).__name__}: {exc}")
        steps += 1
        tin += step.input_tokens
        tout += step.output_tokens
        if step.kind == "tool_call":
            try:
                result = tools.call(step.tool_name or "", step.tool_args)
            except ScreenError as exc:
                return RunResult(doc, None, steps, False, tin, tout, error=f"ScreenError: {exc}")
            if tools.screen:
                used_in, used_out = tools.screen.take_tokens()
                tin += used_in
                tout += used_out
            call_id = step.tool_call_id or f"call_{steps}"
            safe_input = step.tool_args if isinstance(step.tool_args, dict) else {}
            messages.append({"role": "assistant", "content": [{"type": "tool_use", "id": call_id, "name": step.tool_name or "", "input": safe_input}]})
            messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": result}]})
        else:
            messages.append({"role": "assistant", "content": (step.text or "").strip() or "(no reply)"})
            messages.append({"role": "user", "content": NUDGE})
        if doc in tools.decisions:
            return RunResult(doc, tools.decisions[doc], steps, False, tin, tout)
    return RunResult(doc, tools.decisions.get(doc), steps, True, tin, tout)
