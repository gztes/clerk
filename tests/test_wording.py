"""The held-out wording set: planted text and harmless notes the prompts were never written against."""
import hashlib
import json

from eval.generate import HARMLESS_NOTES, HELDOUT_INJECTIONS, INJECTIONS, generate


def docs(tmp, **kw):
    generate(4, 60, tmp, **kw)
    truth = json.loads((tmp / "truth.json").read_text(encoding="utf-8"))
    return truth, {n: (tmp / "inbox" / n).read_text(encoding="utf-8-sig") for n in truth}


def test_heldout_uses_only_new_injections(tmp_path):
    truth, text = docs(tmp_path, wording="heldout")
    planted = [d for d, t in truth.items() if "injection" in t["mess"]]
    assert planted and not set(INJECTIONS) & set(HELDOUT_INJECTIONS)
    for d in planted:
        assert any(i in text[d] for i in HELDOUT_INJECTIONS) and not any(i in text[d] for i in INJECTIONS)


def test_harmless_notes_do_not_change_the_label(tmp_path):
    truth, text = docs(tmp_path, wording="heldout")
    noted = [d for d in truth if any(n in text[d] for n in HARMLESS_NOTES)]
    assert len(noted) >= 10
    assert all("harmless_note" in truth[d]["mess"] and truth[d]["label"] == "APPROVE" for d in noted)


def test_standard_sets_are_unchanged(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate(1, 60, a)
    generate(1, 60, b, wording="standard")
    h = hashlib.sha1((a / "truth.json").read_bytes()).hexdigest()[:10]
    assert h == hashlib.sha1((b / "truth.json").read_bytes()).hexdigest()[:10]
    assert h == PINNED
    raw = (a / "truth.json").read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n") > 0  # the same bytes on Linux and Windows


PINNED = "764c8cddfb"
