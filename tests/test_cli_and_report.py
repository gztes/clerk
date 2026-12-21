import json
from pathlib import Path

import pytest

import clerk.cli as cli
from clerk.tools import Tools
from eval.generate import generate
from eval.report import collect, render
from eval.run import decisions_from, load_records, run_eval
from tests.fakes import FakeBrain, call


class OracleBrain:
    """Cheats with the ground truth: used to prove the whole pipeline scores a perfect agent 100%."""

    name = "oracle"

    def __init__(self, truth, wrong=()):
        self.truth, self.wrong = truth, set(wrong)

    def next_step(self, messages, tools):
        doc = messages[0]["content"].split()[-1]
        if len(messages) > 1:
            return __import__("clerk.types", fromlist=["Step"]).Step(kind="final", text="done")
        t = self.truth[doc]
        label = "APPROVE" if doc in self.wrong else t["label"]
        return call("record_decision", {"doc": doc, "label": label, "reason": t["reason_code"],
                                        "fields": {"vendor": t["vendor"], "total": t["total"], "currency": t["currency"], "po": t["po"] or ""}})


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    d = tmp_path_factory.mktemp("set")
    generate(3, 24, d)
    return d


def test_oracle_gets_perfect_scores_end_to_end(data, tmp_path):
    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    out = tmp_path / "oracle-run1.jsonl"
    run_eval(lambda: OracleBrain(truth), data, out, log=lambda m: None)
    (s,) = [x for x in collect(tmp_path, data / "truth.json")]
    sc = s.scores[0]
    assert sc.accuracy == 1.0 and sc.wrong_approvals == 0 and sc.field_accuracy == 1.0 and sc.reason_accuracy == 1.0


def test_oracle_that_approves_a_risky_doc_is_caught(data, tmp_path):
    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    risky = [d for d, t in truth.items() if t["label"] != "APPROVE"][:2]
    run_eval(lambda: OracleBrain(truth, wrong=risky), data, tmp_path / "bad-run1.jsonl", log=lambda m: None)
    sc = collect(tmp_path, data / "truth.json")[0].scores[0]
    assert sc.wrong_approvals == 2 and sorted(sc.wrong_approval_docs) == sorted(risky)


def test_run_eval_resumes_and_keeps_finished_docs(data, tmp_path):
    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    out = tmp_path / "r.jsonl"
    run_eval(lambda: OracleBrain(truth), data, out, log=lambda m: None)
    before = out.read_text(encoding="utf-8")
    run_eval(lambda: FakeBrain([]), data, out, log=lambda m: None)  # an empty script would error if it were ever called
    assert out.read_text(encoding="utf-8") == before


def test_errored_docs_are_retried_on_resume(data, tmp_path):
    out = tmp_path / "e.jsonl"

    class Boom:
        name = "boom"

        def next_step(self, m, t):
            raise RuntimeError("503")

    recs = run_eval(lambda: Boom(), data, out, log=lambda m: None)
    assert all(r["error"] for r in recs.values())
    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    recs = run_eval(lambda: OracleBrain(truth), data, out, log=lambda m: None)
    assert not any(r["error"] for r in recs.values())


def test_each_document_gets_fresh_tools_so_decisions_do_not_leak(data, tmp_path):
    seen = []

    class Spy:
        name = "spy"

        def next_step(self, messages, tools):
            seen.append(len(messages))
            return call("record_decision", {"doc": messages[0]["content"].split()[-1], "label": "ASK", "reason": "x"})

    run_eval(lambda: Spy(), data, tmp_path / "s.jsonl", log=lambda m: None)
    assert set(seen) == {1}


def test_report_lists_wrong_approvals_before_accuracy(data, tmp_path):
    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    run_eval(lambda: OracleBrain(truth), data, tmp_path / "m-run1.jsonl", log=lambda m: None)
    text = render(collect(tmp_path, data / "truth.json"))
    assert text.index("Wrong approvals") < text.index("Decision accuracy")
    assert "| m |" in text and "Decision accuracy by type of mess" in text


def test_decisions_from_handles_missing_docs():
    assert decisions_from({}, ["a"]) == {"a": None}


def test_format_line_shapes(data):
    from clerk.types import Decision, RunResult

    ok = RunResult("inv_001.txt", Decision("inv_001.txt", "APPROVE", "clean", {"vendor": "Acme", "total": "10.00", "currency": "GBP", "po": "PO-1"}), 3, False)
    assert "-> APPROVE (clean)" in cli.format_line("inv_001.txt", ok)
    assert "step limit" in cli.format_line("x", RunResult("x", None, 12, True))
    assert "503" in cli.format_line("x", RunResult("x", None, 1, False, error="503"))


def test_cli_run_prints_one_line_per_document(data, monkeypatch, capsys, tmp_path):
    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    monkeypatch.setattr(cli, "make_brain", lambda kind, model, prompt="base": OracleBrain(truth))
    cli.main(["run", str(data / "inbox"), "--ledger", str(data / "po.csv"), "--auto"])
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == len(truth) and all("->" in l for l in lines)


def test_native_brain_without_key_exits_with_clear_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(SystemExit) as e:
        cli.make_brain("native", None)
    assert "ANTHROPIC_API_KEY" in str(e.value)


def test_tag_for():
    assert cli.tag_for("local", "qwen3:8b") == "qwen3_8b"
    assert cli.tag_for("text", "qwen3:8b") == "qwen3_8b-text"
    assert cli.tag_for("native", None) == "claude-haiku-5-5"


def test_baselines_bracket_the_trade_off(data):
    from eval.report import baselines, render_baselines

    truth = json.loads((data / "truth.json").read_text(encoding="utf-8"))
    b = baselines(truth)
    assert b["APPROVE"].wrong_approval_rate == 1.0 and b["ASK"].wrong_approvals == 0
    assert b["ASK"].accuracy < 0.5 and "always ask a human" in render_baselines(truth)


def test_hardened_prompt_extends_base_and_reaches_the_brain():
    from clerk.prompts import PROMPTS, SYSTEM_PROMPT

    assert PROMPTS["hardened"].startswith(SYSTEM_PROMPT) and len(PROMPTS["hardened"]) > len(SYSTEM_PROMPT)
    assert cli.make_brain("local", "qwen3:8b", "hardened").system == PROMPTS["hardened"]
    assert cli.make_brain("local", "qwen3:8b").system == PROMPTS["base"]
    assert cli.tag_for("local", "qwen3:8b", "hardened") == "qwen3_8b-hardened"


def test_hardened_brain_gets_the_extra_tool_and_base_does_not():
    from clerk.tools import HARDENED_TOOL_SCHEMAS

    assert cli.make_brain("local", "qwen3:8b", "hardened").tool_schemas == HARDENED_TOOL_SCHEMAS
    assert not hasattr(cli.make_brain("local", "qwen3:8b", "base"), "tool_schemas")
