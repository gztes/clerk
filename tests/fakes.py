from clerk.types import Step


def call(name, args, tin=10, tout=5):
    return Step(kind="tool_call", tool_name=name, tool_args=args, tool_call_id=None, input_tokens=tin, output_tokens=tout)


def final(text="done", tin=10, tout=5):
    return Step(kind="final", text=text, input_tokens=tin, output_tokens=tout)


class FakeBrain:
    """Plays back a fixed script of Steps, or calls a function(messages) -> Step."""

    name = "fake"

    def __init__(self, script):
        self.script = script
        self.seen: list[list[dict]] = []
        self._i = 0

    def next_step(self, messages, tools):
        self.seen.append([dict(m) for m in messages])
        if callable(self.script):
            return self.script(messages)
        step = self.script[min(self._i, len(self.script) - 1)]
        self._i += 1
        return step
