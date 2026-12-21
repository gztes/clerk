import pytest

from clerk.loop import run_document
from clerk.tools import Tools
from tests.fakes import FakeBrain, call, final

LEDGER = "po,vendor,currency,amount,status\nPO-1,Acme Ltd,GBP,1240.00,open\n"


@pytest.fixture
def tools(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.txt").write_text("Acme Ltd invoice PO-1 GBP 1,240.00")
    (tmp_path / "po.csv").write_text(LEDGER)
    return Tools(inbox, tmp_path / "po.csv", ask=lambda q: "no human available")


def rec(label="APPROVE"):
    return call("record_decision", {"doc": "a.txt", "label": label, "reason": "clean", "fields": {"po": "PO-1"}})


def test_stops_after_record_decision(tools):
    brain = FakeBrain([call("read_file", {"name": "a.txt"}), call("search_ledger", {"po": "PO-1"}), rec()])
    r = run_document("a.txt", brain, tools)
    assert r.steps == 3 and r.decision.label == "APPROVE" and not r.hit_limit and r.error is None


def test_step_limit_sets_hit_limit_and_no_decision(tools):
    brain = FakeBrain([call("list_dir", {})])
    r = run_document("a.txt", brain, tools, max_steps=4)
    assert r.hit_limit and r.decision is None and r.steps == 4


def test_unknown_tool_name_returns_error_to_brain_and_continues(tools):
    brain = FakeBrain([call("rm_rf", {}), rec()])
    r = run_document("a.txt", brain, tools)
    assert r.decision is not None
    assert "unknown tool" in str(brain.seen[1][-1]["content"])


def test_malformed_args_do_not_raise(tools):
    brain = FakeBrain([call("read_file", "not a dict"), call("read_file", {"wrong": 1}), rec()])
    r = run_document("a.txt", brain, tools)
    assert r.decision is not None and r.error is None


def test_token_totals_are_summed(tools):
    brain = FakeBrain([call("list_dir", {}, tin=100, tout=7), rec()])
    r = run_document("a.txt", brain, tools)
    assert (r.input_tokens, r.output_tokens) == (110, 12)


def test_text_only_reply_is_nudged_then_can_still_decide(tools):
    brain = FakeBrain([final("I think it is fine"), rec()])
    r = run_document("a.txt", brain, tools)
    assert r.decision is not None and r.steps == 2
    assert "record_decision" in str(brain.seen[1][-1]["content"])


def test_second_record_decision_cannot_overwrite(tools):
    brain = FakeBrain([rec("FLAG")])
    run_document("a.txt", brain, tools)
    assert tools.record_decision("a.txt", "APPROVE", "x").startswith("error:")
    assert tools.decisions["a.txt"].label == "FLAG"


def test_brain_exception_is_reported_not_raised(tools):
    class Boom:
        name = "boom"

        def next_step(self, messages, tools):
            raise RuntimeError("503 overloaded")

    r = run_document("a.txt", Boom(), tools)
    assert r.decision is None and "503" in r.error


def test_ask_human_in_auto_mode_returns_fixed_string(tools):
    brain = FakeBrain([call("ask_human", {"question": "which PO?"}), rec("ASK")])
    run_document("a.txt", brain, tools)
    assert "no human available" in str(brain.seen[1][-1]["content"])


def test_loop_offers_the_brains_own_tool_list(tools):
    offered = []

    class Brain:
        name = "b"
        tool_schemas = [{"name": "only_this"}]

        def next_step(self, messages, schemas):
            offered.append(schemas)
            return rec()

    run_document("a.txt", Brain(), tools)
    assert offered == [[{"name": "only_this"}]]
