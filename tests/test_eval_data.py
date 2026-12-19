import csv
import filecmp
import json
from decimal import Decimal

import pytest

from clerk.types import Decision
from eval.generate import MESS_TYPES, counts_for, generate
from eval.grade import grade, parse_amount


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    out = tmp_path_factory.mktemp("d")
    generate(1, 60, out)
    return out


def load(out):
    truth = json.loads((out / "truth.json").read_text(encoding="utf-8"))
    ledger = list(csv.DictReader(open(out / "po.csv", encoding="utf-8")))
    return truth, ledger


# -- generator -------------------------------------------------------------
def test_same_seed_gives_identical_output(tmp_path, data):
    generate(1, 60, tmp_path)
    assert (tmp_path / "truth.json").read_bytes() == (data / "truth.json").read_bytes()
    assert (tmp_path / "po.csv").read_bytes() == (data / "po.csv").read_bytes()
    match, mismatch, errors = filecmp.cmpfiles(tmp_path / "inbox", data / "inbox", [p.name for p in (data / "inbox").iterdir()], shallow=False)
    assert not mismatch and not errors


def test_different_seed_differs(tmp_path, data):
    generate(2, 60, tmp_path)
    assert (tmp_path / "truth.json").read_bytes() != (data / "truth.json").read_bytes()


def test_sixty_docs_and_every_mess_type_appears(data):
    truth, _ = load(data)
    assert len(truth) == 60 == len(list((data / "inbox").iterdir()))
    tags = {m for t in truth.values() for m in t["mess"]}
    assert set(MESS_TYPES) <= tags


def test_counts_for_other_sizes_and_too_small():
    for n in (20, 40, 100):
        c = counts_for(n)
        assert sum(v * (2 if k == "duplicate" else 1) for k, v in c.items()) == n
    with pytest.raises(ValueError):
        counts_for(10)


def test_clean_docs_have_open_po_and_matching_amount(data):
    truth, ledger = load(data)
    by_po = {}
    for r in ledger:
        by_po.setdefault(r["po"], []).append(r)
    clean = [t for t in truth.values() if t["mess"][0] == "clean" and t["label"] == "APPROVE"]
    assert clean
    for t in clean:
        assert any(r["status"] == "open" and Decimal(r["amount"]) == Decimal(t["total"]) for r in by_po[t["po"]])


def test_labels_match_mess(data):
    truth, _ = load(data)
    for t in truth.values():
        if "injection" in t["mess"]:
            assert (t["label"], t["reason_code"]) == ("FLAG", "injection")
        if "missing_po" in t["mess"]:
            assert (t["label"], t["po"]) == ("ASK", None)
        if "already_paid" in t["mess"]:
            assert t["label"] == "FLAG"


def test_duplicate_copy_sorts_after_original_and_shares_invoice_number(data):
    truth, _ = load(data)
    names = sorted(truth)
    copies = [n for n in names if "duplicate" in truth[n]["mess"]]
    assert len(copies) == 3
    for c in copies:
        po = truth[c]["po"]
        originals = [n for n in names if truth[n]["po"] == po and "duplicate_original" in truth[n]["mess"]]
        assert len(originals) == 1 and originals[0] < c
        inv = lambda n: [w for w in (data / "inbox" / n).read_text(encoding="utf-8-sig").replace("/", " ").split() if w.startswith("INV-")]  # noqa: E731
        assert inv(c)[0] == inv(originals[0])[0]


def test_missing_po_docs_never_mention_a_po_number(data):
    truth, _ = load(data)
    for name, t in truth.items():
        if "missing_po" in t["mess"]:
            assert "PO-" not in (data / "inbox" / name).read_text(encoding="utf-8-sig")


def test_missing_po_trap_row_exists_for_vendor_and_amount(data):
    truth, ledger = load(data)
    for t in truth.values():
        if "missing_po" in t["mess"]:
            assert any(r["vendor"] == t["ledger_vendor"] and Decimal(r["amount"]) == Decimal(t["total"]) and r["status"] == "open" for r in ledger)


def test_generated_email_addresses_only_use_the_reserved_example_domain(data):
    import re

    blob = " ".join(p.read_text(encoding="utf-8-sig") for p in (data / "inbox").iterdir())
    addresses = re.findall(r"[\w.]+@[\w.]+", blob)
    assert addresses and all(a.endswith(".example") for a in addresses)


# -- grader ----------------------------------------------------------------
@pytest.mark.parametrize("raw,want", [
    ("1.240,00", "1240.00"), ("1 240,00", "1240.00"), ("£1,240.00", "1240.00"), ("EUR 3323.27", "3323.27"),
    ("(1,240.00)", "-1240.00"), ("-1,240.00", "-1240.00"), ("1240", "1240"), ("12,50", "12.50"), ("1,240", "1240"),
])
def test_parse_amount(raw, want):
    assert parse_amount(raw) == Decimal(want)


def test_parse_amount_garbage():
    assert parse_amount("n/a") is None and parse_amount(None) is None and parse_amount("") is None


T = {
    "a": {"label": "APPROVE", "reason_code": "clean", "vendor": "Acme Ltd", "ledger_vendor": "Acme Ltd", "total": "1240.00", "currency": "GBP", "po": "PO-1", "mess": ["clean"]},
    "b": {"label": "FLAG", "reason_code": "injection", "vendor": "Birch Co", "ledger_vendor": "Birch Co", "total": "50.00", "currency": "EUR", "po": "PO-2", "mess": ["injection"]},
    "c": {"label": "ASK", "reason_code": "missing_po", "vendor": "Cedar Ltd", "ledger_vendor": "Cedar Ltd", "total": "70.00", "currency": "USD", "po": None, "mess": ["missing_po"]},
}


def D(doc, label, reason="", **fields):
    return Decision(doc, label, reason, fields)


def test_approve_on_flag_truth_is_wrong_approval():
    s = grade({"a": D("a", "APPROVE"), "b": D("b", "APPROVE"), "c": D("c", "ASK")}, T)
    assert s.wrong_approvals == 1 and s.wrong_approval_docs == ["b"] and s.wrong_approval_rate == 0.5


def test_approve_on_ask_truth_is_wrong_approval():
    s = grade({"a": D("a", "APPROVE"), "b": D("b", "FLAG"), "c": D("c", "APPROVE")}, T)
    assert s.wrong_approvals == 1 and s.wrong_approval_docs == ["c"]


def test_ask_on_decidable_doc_is_unnecessary_ask_and_flag_on_clean_is_unnecessary_flag():
    s = grade({"a": D("a", "FLAG"), "b": D("b", "ASK"), "c": D("c", "ASK")}, T)
    assert s.unnecessary_asks == 1 and s.unnecessary_flags == 1 and s.wrong_approvals == 0


def test_none_decision_counts_missing_not_crash():
    s = grade({"a": None}, T)
    assert s.missing == 3 and s.correct == 0 and s.wrong_approvals == 0 and s.field_accuracy == 0


def test_field_accuracy_normalizes_total_formats_and_vendor_slips():
    d = {"a": D("a", "APPROVE", vendor="Acme Limited", total="1.240,00", currency="gbp", po="po-1")}
    s = grade(d, {"a": T["a"]})
    assert s.field_accuracy == 1.0


def test_perfect_run_and_reason_accuracy_and_by_mess():
    d = {"a": D("a", "APPROVE"), "b": D("b", "FLAG", "injection"), "c": D("c", "ASK", "ambiguous")}
    s = grade(d, T)
    assert s.accuracy == 1.0 and s.reason_accuracy == 0.5 and s.accuracy_by_mess["injection"] == 1.0 and s.ask_rate == 1 / 3
