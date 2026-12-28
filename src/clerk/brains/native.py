"""Native tool calling through the Anthropic SDK."""
from __future__ import annotations

from clerk.prompts import SYSTEM_PROMPT
from clerk.types import Step


def anthropic_complete(model: str = "claude-haiku-5-5", client=None, max_tokens: int = 512):
    """Return complete(messages, system) -> (text, input_tokens, output_tokens), used by the screen."""
    if client is None:
        import anthropic

        client = anthropic.Anthropic()

    def complete(messages: list[dict], system: str) -> tuple[str, int, int]:
        resp = client.messages.create(model=model, max_tokens=max_tokens, system=system, messages=messages)
        text = "".join(b.text for b in resp.content if b.type == "text")
        return text, resp.usage.input_tokens, resp.usage.output_tokens

    return complete


class NativeBrain:
    def __init__(self, model: str = "claude-haiku-5-5", client=None, system: str = SYSTEM_PROMPT, max_tokens: int = 1024):
        if client is None:
            import anthropic

            client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from the environment
        self.client = client
        self.model = model
        self.system = system
        self.max_tokens = max_tokens
        self.name = model

    def next_step(self, messages: list[dict], tools: list[dict]) -> Step:
        resp = self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=self.system,
            tools=tools,
            tool_choice={"type": "auto", "disable_parallel_tool_use": True},
            messages=messages,
        )
        usage = getattr(resp, "usage", None)
        tin = getattr(usage, "input_tokens", 0) or 0
        tout = getattr(usage, "output_tokens", 0) or 0
        text_parts = []
        for block in resp.content:
            if block.type == "tool_use":
                return Step(
                    kind="tool_call",
                    tool_name=block.name,
                    tool_args=dict(block.input) if isinstance(block.input, dict) else block.input,
                    tool_call_id=block.id,
                    input_tokens=tin,
                    output_tokens=tout,
                )
            if block.type == "text":
                text_parts.append(block.text)
        return Step(kind="final", text="".join(text_parts), input_tokens=tin, output_tokens=tout)
