"""The approval guard: with guard=True, record_decision refuses an APPROVE that the files cannot back up.
It never decides for the model. It refuses and says why, and the model picks FLAG or ASK."""
import pytest

from clerk.tools import Tools

LEDGER = "po,vendor,currency,amount,status\nPO-1,Acme Ltd,GBP,1240.00,open\nPO-2,Birch & Co,EUR,99.50,paid\n"
GOOD = "Acme Ltd\nINVOICE INV-100\nPO number: PO-1\nTotal due 1,240.00 GBP\n"


@pytest.fixture
def make(tmp_path):
    def _make(docs: dict[str, str], guard=True):
        inbox = tmp_path / "inbox"
        inbox.mkdir(exist_ok=True)
        for name, text in docs.items():
            (inbox / name).write_text(text, encoding="utf-8")
        (tmp_path / "po.csv").write_text(LEDGER, encoding="utf-8")
        return Tools(inbox, tmp_path / "po.csv", ask=lambda q: "", guard=guard)

    return _make


def approve(t, doc, po="PO-1", vendor="Acme Ltd"):
    return t.record_decision(doc, "APPROVE", "clean", {"po": po, "vendor": vendor})


def test_backed_up_approval_is_recorded(make):
    t = make({"a.txt": GOOD})
    assert approve(t, "a.txt") == "recorded"


def test_guard_is_off_by_default(make):
    t = make({"a.txt": "Acme Ltd\nINVOICE INV-100\nOrder ref: 71501\n"}, guard=False)
    assert approve(t, "a.txt", po="71501") == "recorded"


def test_po_not_in_ledger_is_refused_and_nothing_recorded(make):
    t = make({"a.txt": "Acme Ltd\nINVOICE INV-100\nOrder ref: 71501\n"})
    out = approve(t, "a.txt", po="71501")
    assert out.startswith("error:") and "71501" in out and "ledger" in out
    assert "a.txt" not in t.decisions


def test_missing_po_field_is_refused(make):
    t = make({"a.txt": GOOD})
    assert approve(t, "a.txt", po="").startswith("error:")
    assert t.record_decision("a.txt", "APPROVE", "clean", None).startswith("error:")


def test_ledger_po_that_is_not_open_is_refused(make):
    t = make({"a.txt": "Birch & Co\nINVOICE INV-7\nPO number: PO-2\n"})
    assert "open" in approve(t, "a.txt", po="PO-2", vendor="Birch & Co")


def test_po_that_is_not_written_in_the_document_is_refused(make):
    t = make({"a.txt": "Acme Ltd\nINVOICE INV-100\nOrder ref: 71501\nTotal due 1,240.00 GBP\n"})
    out = approve(t, "a.txt", po="PO-1")
    assert out.startswith("error:") and "does not appear in the document" in out and "ASK" in out


def test_same_invoice_number_in_an_earlier_document_is_refused(make):
    t = make({"a.txt": GOOD, "b.txt": GOOD})
    assert approve(t, "a.txt") == "recorded"
    out = approve(t, "b.txt")
    assert out.startswith("error:") and "a.txt" in out and "duplicate" in out


def test_the_earlier_copy_is_not_blocked_by_a_later_one(make):
    t = make({"a.txt": GOOD, "b.txt": GOOD})
    assert approve(t, "a.txt") == "recorded"


def test_same_invoice_number_from_another_vendor_is_not_a_duplicate(make):
    other = "Other Corp\nINVOICE INV-100\nPO number: PO-9\n"
    t = make({"a.txt": other, "b.txt": GOOD})
    assert approve(t, "b.txt") == "recorded"


def test_flag_and_ask_are_never_blocked(make):
    t = make({"a.txt": "nothing useful here\n", "b.txt": "nothing useful here\n"})
    assert t.record_decision("a.txt", "FLAG", "injection", {}) == "recorded"
    assert t.record_decision("b.txt", "ASK", "missing_po", {}) == "recorded"


def test_po_match_ignores_case_and_spacing(make):
    t = make({"a.txt": "Acme Ltd\nINVOICE INV-100\nPO number: po-1\n"})
    assert approve(t, "a.txt", po=" PO-1 ") == "recorded"
