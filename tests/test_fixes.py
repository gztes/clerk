"""Regression tests for defects found by the independent verification pass."""
import json
import os
import random
import re
from decimal import Decimal

import pytest

from clerk.brains.text import parse_action
from clerk.loop import run_document
from clerk.tools import Tools
from eval.generate import _make_spec, _typo, generate
from eval.grade import parse_amount
from eval.report import collect
from eval.run import run_eval
from tests.fakes import FakeBrain, call, final

LEDGER = "po,vendor,currency,amount,status\nPO-1,Acme Ltd,GBP,1240.00,open\n"


@pytest.fixture
def tools(tmp_path):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "a.txt").write_text("Acme invoice PO-1")
    (tmp_path / "po.csv").write_text(LEDGER)
    return Tools(inbox, tmp_path / "po.csv", ask=lambda q: "no")


# -- tools: one decision per document, no aliases ----------------------------
@pytest.mark.parametrize("alias", ["A.TXT", "a.txt.", "a.txt ", "a.txt::$DATA", "./a.txt"])
def test_alias_names_cannot_create_a_second_decision(tools, alias):
    assert tools.record_decision("a.txt", "FLAG", "duplicate") == "recorded"
    assert tools.record_decision(alias, "APPROVE", "clean").startswith("error:")
    assert list(tools.decisions) == ["a.txt"] and tools.decisions["a.txt"].label == "FLAG"


def test_read_file_also_refuses_aliases(tools):
    assert tools.read_file("A.TXT").startswith("error:")


def test_search_inbox_skips_symlinks_that_leave_the_inbox(tools, tmp_path):
    outside = tmp_path / "outside.txt"
    outside.write_text("secret needle")
    try:
        os.symlink(outside, tools.inbox / "link.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted here")
    assert tools.search_inbox("needle") == []


# -- loop: whitespace-only replies --------------------------------------------
def test_whitespace_only_reply_is_replaced_before_it_reaches_the_api(tools):
    brain = FakeBrain([final("\n  "), call("record_decision", {"doc": "a.txt", "label": "ASK", "reason": "x"})])
    run_document("a.txt", brain, tools)
    assistant_turn = brain.seen[1][-2]
    assert assistant_turn["role"] == "assistant" and assistant_turn["content"] == "(no reply)"


# -- text protocol parsing -----------------------------------------------------
def test_parse_action_takes_the_first_action_line_and_ignores_trailing_braces():
    assert parse_action('ACTION: list_dir {}\nACTION: read_file {"name": "b"}') == ("list_dir", {})
    assert parse_action('ACTION: read_file {"name": "a.txt"}\nthat was {easy}') == ("read_file", {"name": "a.txt"})


def test_parse_action_rejects_arguments_it_cannot_read_instead_of_using_empty_args():
    assert parse_action('ACTION: read_file({"name": "a"})') is None
    assert parse_action("ACTION: read_file name=a.txt") is None
    assert parse_action('ACTION: search_ledger ["x"]') is None


def test_parse_action_only_counts_action_at_the_start_of_a_line():
    assert parse_action("I think ACTION: is next") is None
    assert parse_action("  ACTION: list_dir") == ("list_dir", {})


def test_parse_action_handles_braces_inside_json_strings_and_multiline_json():
    assert parse_action('ACTION: record_decision {"doc": "a", "reason": "weird } brace"}') == ("record_decision", {"doc": "a", "reason": "weird } brace"})
    assert parse_action('ACTION: search_ledger {\n  "po": "PO-1"\n}') == ("search_ledger", {"po": "PO-1"})


# -- parse_amount ----------------------------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("1,24", "1.24"), ("12.345,67", "12345.67"), ("€ 3 323,27", "3323.27"), ("(50.00)", "-50.00"), ("GBP -10.5", "-10.5"),
    ("1 240.00", "1240.00"), ("0,5", "0.5"), ("1\u00a0240,00", "1240.00"), ("EUR 1.240,00-", "-1240.00"), ("(1.240,00 EUR)", "-1240.00"),
    ("1240.00 GBP (net 1033.33)", "1240.00"), ("1e3", "1"), ("£1,240.00", "1240.00"), ("-1,240.00", "-1240.00"),
])
def test_parse_amount_tricky_strings(raw, want):
    assert parse_amount(raw) == Decimal(want)


# -- generator -------------------------------------------------------------------
def test_amount_mismatch_documents_keep_vat_positive_and_consistent():
    for seed in range(200):
        rng = random.Random(seed)
        s = _make_spec(rng, "amount_mismatch", [f"PO-{i}" for i in range(50)], [f"INV-{i}" for i in range(50)])
        assert s.total - s.net > 0 and s.total != s.ledger_total
        assert abs(s.total - round(s.net * 1.2)) <= 1


def test_vendor_typo_always_changes_the_name_even_without_a_suffix():
    for seed in range(100):
        for name in ("Meridian Print Co", "Harbourline Supplies Ltd", "Marlow & Finch Ltd"):
            assert _typo(random.Random(seed), name) != name


@pytest.mark.parametrize("seed,n", [(1, 60), (2, 60), (3, 100)])
def test_invoice_numbers_are_unique_apart_from_duplicate_copies(tmp_path, seed, n):
    generate(seed, n, tmp_path)
    truth = json.loads((tmp_path / "truth.json").read_text(encoding="utf-8"))
    numbers = [re.search(r"INV-\d+", (tmp_path / "inbox" / d).read_text(encoding="utf-8-sig")).group(0) for d in sorted(truth)]
    copies = sum(1 for t in truth.values() if "duplicate" in t["mess"])
    assert len(set(numbers)) == len(numbers) - copies


# -- eval bookkeeping --------------------------------------------------------------
def test_results_for_another_eval_set_are_refused(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate(1, 20, a)
    generate(2, 20, b)
    res = tmp_path / "res"
    truth = json.loads((a / "truth.json").read_text(encoding="utf-8"))

    class Ask:
        name = "ask"

        def next_step(self, messages, tools):
            return call("record_decision", {"doc": messages[0]["content"].split()[-1], "label": "ASK", "reason": "x"})

    run_eval(lambda: Ask(), a, res / "m-run1.jsonl", log=lambda m: None)
    assert collect(res, a / "truth.json")
    with pytest.raises(ValueError):
        collect(res, b / "truth.json")
    with pytest.raises(ValueError):
        run_eval(lambda: Ask(), b, res / "m-run1.jsonl", log=lambda m: None)
    assert len(truth) == 20


def test_main_table_shows_ask_rate_and_run_count(tmp_path):
    from eval.report import render

    d = tmp_path / "d"
    generate(1, 20, d)

    class Ask:
        name = "ask"

        def next_step(self, messages, tools):
            return call("record_decision", {"doc": messages[0]["content"].split()[-1], "label": "ASK", "reason": "x"})

    run_eval(lambda: Ask(), d, tmp_path / "r" / "m-run1.jsonl", log=lambda m: None)
    text = render(collect(tmp_path / "r", d / "truth.json"))
    assert "| Ask rate |" in text and "m (1 run)" in text and "100%" in text
