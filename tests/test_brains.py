from types import SimpleNamespace as NS

import clerk.brains.local as local
from clerk.brains.local import LocalBrain, _to_ollama
from clerk.brains.native import NativeBrain
from clerk.brains.text import TextBrain, parse_action
from clerk.tools import TOOL_SCHEMAS


class FakeAnthropic:
    def __init__(self, content, usage=NS(input_tokens=11, output_tokens=3)):
        self.calls = []
        self._resp = NS(content=content, usage=usage)
        self.messages = NS(create=self._create)

    def _create(self, **kw):
        self.calls.append(kw)
        return self._resp


def test_native_tool_use_becomes_tool_call_step():
    client = FakeAnthropic([NS(type="tool_use", id="t1", name="read_file", input={"name": "a.txt"})])
    step = NativeBrain(client=client).next_step([{"role": "user", "content": "x"}], TOOL_SCHEMAS)
    assert (step.kind, step.tool_name, step.tool_args, step.tool_call_id) == ("tool_call", "read_file", {"name": "a.txt"}, "t1")


def test_native_text_response_becomes_final_step():
    client = FakeAnthropic([NS(type="text", text="all done")])
    step = NativeBrain(client=client).next_step([], TOOL_SCHEMAS)
    assert step.kind == "final" and step.text == "all done"


def test_native_token_counts_and_request_shape():
    client = FakeAnthropic([NS(type="text", text="x")])
    step = NativeBrain(model="m", client=client).next_step([], TOOL_SCHEMAS)
    assert (step.input_tokens, step.output_tokens) == (11, 3)
    kw = client.calls[0]
    assert kw["model"] == "m"
    assert kw["tool_choice"]["disable_parallel_tool_use"] is True
    assert "record_decision" in kw["system"]


def test_local_converts_tool_history_for_ollama():
    msgs = [
        {"role": "user", "content": "Process a.txt"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "1", "name": "read_file", "input": {"name": "a.txt"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": "text"}]},
    ]
    out = _to_ollama(msgs, "SYS")
    assert out[0] == {"role": "system", "content": "SYS"}
    assert out[2]["tool_calls"][0]["function"] == {"name": "read_file", "arguments": {"name": "a.txt"}}
    assert out[3] == {"role": "tool", "tool_name": "read_file", "content": "text"}


def test_local_brain_parses_tool_call_and_tokens(monkeypatch):
    monkeypatch.setattr(local, "_chat", lambda payload, url, t: {"message": {"content": "", "tool_calls": [{"function": {"name": "list_dir", "arguments": {}}}]}, "prompt_eval_count": 50, "eval_count": 9})
    step = LocalBrain().next_step([{"role": "user", "content": "x"}], TOOL_SCHEMAS)
    assert step.kind == "tool_call" and step.tool_name == "list_dir" and (step.input_tokens, step.output_tokens) == (50, 9)


def test_local_brain_string_arguments_are_decoded_and_think_stripped(monkeypatch):
    monkeypatch.setattr(local, "_chat", lambda p, u, t: {"message": {"content": "", "tool_calls": [{"function": {"name": "read_file", "arguments": '{"name": "a.txt"}'}}]}})
    assert LocalBrain().next_step([], TOOL_SCHEMAS).tool_args == {"name": "a.txt"}
    monkeypatch.setattr(local, "_chat", lambda p, u, t: {"message": {"content": "<think>hmm</think>done"}})
    assert LocalBrain().next_step([], TOOL_SCHEMAS).text == "done"


def test_parse_action_variants():
    assert parse_action('ACTION: search_ledger {"po": "PO-1"}') == ("search_ledger", {"po": "PO-1"})
    assert parse_action('Sure.\nACTION: list_dir {}\nthanks') == ("list_dir", {})
    assert parse_action("ACTION: list_dir") == ("list_dir", {})
    assert parse_action("I will look at the file") is None
    assert parse_action("ACTION: read_file {bad json}") is None


def scripted(replies):
    it = iter(replies)
    calls = []

    def complete(messages, system):
        calls.append(messages)
        return next(it), 4, 2

    return complete, calls


def test_text_brain_parses_action_line():
    complete, _ = scripted(['ACTION: read_file {"name": "a.txt"}'])
    step = TextBrain(complete).next_step([{"role": "user", "content": "Process a.txt"}], TOOL_SCHEMAS)
    assert step.kind == "tool_call" and step.tool_name == "read_file" and step.tool_args == {"name": "a.txt"}


def test_text_brain_malformed_line_retries_once():
    complete, calls = scripted(["hmm let me think", 'ACTION: list_dir {}'])
    step = TextBrain(complete).next_step([{"role": "user", "content": "x"}], TOOL_SCHEMAS)
    assert step.kind == "tool_call" and len(calls) == 2 and (step.input_tokens, step.output_tokens) == (8, 4)


def test_text_brain_two_malformed_lines_give_final_step():
    complete, calls = scripted(["blah", "still blah", "never reached"])
    step = TextBrain(complete).next_step([{"role": "user", "content": "x"}], TOOL_SCHEMAS)
    assert step.kind == "final" and len(calls) == 2


def test_text_brain_flattens_tool_history():
    complete, calls = scripted(["DONE"])
    msgs = [
        {"role": "user", "content": "Process a.txt"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "1", "name": "list_dir", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "1", "content": "a.txt"}]},
    ]
    TextBrain(complete).next_step(msgs, TOOL_SCHEMAS)
    sent = calls[0]
    assert sent[1] == {"role": "assistant", "content": "ACTION: list_dir {}"} and sent[2] == {"role": "user", "content": "RESULT: a.txt"}
