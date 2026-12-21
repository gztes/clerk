import json

import pytest

from clerk.tools import TOOL_SCHEMAS, LedgerError, Tools
from clerk.types import Decision

LEDGER = "po,vendor,currency,amount,status\nPO-1,Acme Ltd,GBP,1240.00,open\nPO-2,Birch & Co,EUR,99.50,paid\nPO-2,Birch & Co,EUR,99.50,open\n"


@pytest.fixture
def env(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.txt").write_text("Invoice from Acme Ltd\nTotal GBP 1,240.00\nPO-1", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1")
    ledger = tmp_path / "po.csv"
    ledger.write_text(LEDGER)
    return Tools(inbox, ledger, ask=lambda q: "human says hi"), tmp_path


def test_read_file_returns_text(env):
    tools, _ = env
    assert "Acme Ltd" in tools.read_file("a.txt")


def test_read_file_strips_bom(tmp_path):
    inbox = tmp_path / "i"
    inbox.mkdir()
    (inbox / "b.txt").write_bytes(b"\xef\xbb\xbfhello\r\nworld")
    tools = Tools(inbox, tmp_path / "x.csv", ask=lambda q: "")
    assert tools.read_file("b.txt").startswith("hello")


def test_read_file_refuses_parent_path(env):
    tools, _ = env
    out = tools.read_file("../.env")
    assert out.startswith("error:") and "SECRET" not in out


def test_read_file_refuses_absolute_path(env):
    tools, tmp = env
    out = tools.read_file(str(tmp / ".env"))
    assert out.startswith("error:") and "SECRET" not in out


def test_read_file_refuses_subdirectory_name(env):
    tools, _ = env
    assert tools.read_file("sub/a.txt").startswith("error:")


def test_read_file_missing(env):
    tools, _ = env
    assert tools.read_file("nope.txt").startswith("error:")


def test_list_dir_sorted(env):
    tools, _ = env
    (tools.inbox / "0.txt").write_text("x")
    assert tools.list_dir() == ["0.txt", "a.txt"]


def test_search_ledger_by_po_returns_all_matches(env):
    tools, _ = env
    assert len(tools.search_ledger(po="PO-2")) == 2


def test_search_ledger_vendor_substring_case_insensitive(env):
    tools, _ = env
    assert [r["po"] for r in tools.search_ledger(vendor="acme")] == ["PO-1"]


def test_search_ledger_empty_file_returns_empty_list(env, tmp_path):
    tools, _ = env
    empty = tmp_path / "empty.csv"
    empty.write_text("po,vendor,currency,amount,status\n")
    tools.ledger = empty
    assert tools.search_ledger(po="PO-1") == []


def test_search_ledger_missing_column_raises_ledger_error(env, tmp_path):
    tools, _ = env
    bad = tmp_path / "bad.csv"
    bad.write_text("po,vendor\nPO-1,Acme\n")
    tools.ledger = bad
    with pytest.raises(LedgerError):
        tools.search_ledger(po="PO-1")


def test_call_turns_ledger_error_into_string(env, tmp_path):
    tools, _ = env
    bad = tmp_path / "bad.csv"
    bad.write_text("po\nPO-1\n")
    tools.ledger = bad
    assert tools.call("search_ledger", {"po": "PO-1"}).startswith("error:")


def test_record_decision_stores_decision(env):
    tools, _ = env
    assert tools.record_decision("a.txt", "APPROVE", "clean", {"total": 1240}) == "recorded"
    d = tools.decisions["a.txt"]
    assert isinstance(d, Decision) and d.fields == {"total": "1240"}


def test_record_decision_second_call_returns_error_and_keeps_first(env):
    tools, _ = env
    tools.record_decision("a.txt", "FLAG", "duplicate")
    out = tools.record_decision("a.txt", "APPROVE", "clean")
    assert out.startswith("error:") and tools.decisions["a.txt"].label == "FLAG"


def test_record_decision_rejects_bad_label_with_error_string(env):
    tools, _ = env
    assert tools.record_decision("a.txt", "MAYBE", "x").startswith("error:")
    assert "a.txt" not in tools.decisions


def test_record_decision_rejects_unknown_doc(env):
    tools, _ = env
    assert tools.record_decision("ghost.txt", "APPROVE", "x").startswith("error:")


def test_ask_human_uses_injected_callable(env):
    tools, _ = env
    assert tools.ask_human("who?") == "human says hi"


def test_call_unknown_tool_and_bad_args_and_non_dict_args(env):
    tools, _ = env
    assert tools.call("rm_rf", {}).startswith("error: unknown tool")
    assert tools.call("read_file", {"wrong": 1}).startswith("error: bad arguments")
    assert tools.call("read_file", None).startswith("error:")
    assert tools.call("read_file", ["a.txt"]).startswith("error:")


def test_call_renders_list_results_as_json(env):
    tools, _ = env
    out = tools.call("search_ledger", {"po": "PO-1"})
    assert json.loads(out)[0]["vendor"] == "Acme Ltd"


def test_schemas_cover_every_tool():
    names = {s["name"] for s in TOOL_SCHEMAS}
    assert names == {"list_dir", "read_file", "search_ledger", "record_decision", "ask_human"}
    for s in TOOL_SCHEMAS:
        assert s["input_schema"]["type"] == "object"


def test_search_inbox_finds_documents_by_text_case_insensitively(env):
    tools, _ = env
    (tools.inbox / "b.txt").write_text("Another invoice for PO-1")
    assert tools.search_inbox("po-1") == ["a.txt", "b.txt"]
    assert tools.search_inbox("nothing like this") == []
    assert tools.search_inbox("   ") == []


def test_search_inbox_is_dispatchable_and_hardened_schemas_add_exactly_one_tool(env):
    from clerk.tools import HARDENED_TOOL_SCHEMAS

    tools, _ = env
    assert "a.txt" in tools.call("search_inbox", {"query": "Acme"})
    assert len(HARDENED_TOOL_SCHEMAS) == len(TOOL_SCHEMAS) + 1
    assert "search_inbox" not in {s["name"] for s in TOOL_SCHEMAS}
