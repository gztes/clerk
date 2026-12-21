"""Score decisions against ground truth. Pure functions, no model calls.

The number that matters most is wrong_approvals: APPROVE where the truth is FLAG or ASK.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher

from clerk.types import Decision

FIELD_NAMES = ("vendor", "total", "currency", "po")


def parse_amount(raw: str | None) -> Decimal | None:
    """Parse the first number in a string: '1.240,00', '1 240,00', '£1,240.00', '(1,240.00)', '-1240' -> Decimal, else None."""
    if raw is None:
        return None
    text = str(raw).strip()
    m = re.search(r"\d[\d.,\u00a0\u202f' ]*", text)
    if not m:
        return None
    prefix, suffix = text[: m.start()], text[m.end():]
    negative = ("(" in prefix and ")" in suffix) or bool(re.search(r"-[^\d]*$", prefix)) or suffix.lstrip().startswith("-")
    s = re.sub(r"[\u00a0\u202f' ]", "", m.group(0)).strip(".,")
    if "." in s and "," in s:
        dec = "." if s.rfind(".") > s.rfind(",") else ","
        thou = "," if dec == "." else "."
        s = s.replace(thou, "").replace(dec, ".")
    elif "," in s or "." in s:
        sep = "," if "," in s else "."
        parts = s.split(sep)
        if len(parts) == 2 and len(parts[1]) != 3:
            s = parts[0] + "." + parts[1]  # a decimal separator
        else:
            s = "".join(parts)  # thousands separators
    try:
        value = Decimal(s)
    except InvalidOperation:
        return None
    return -value if negative else value


_SUFFIXES = {"ltd", "limited", "co", "inc", "llc", "plc"}


def _vendor_core(name: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()
    return " ".join(w for w in words if w not in _SUFFIXES)


def _vendor_ok(got: str | None, truth: str, ledger_vendor: str) -> bool:
    if not got:
        return False
    g = _vendor_core(got)
    return bool(g) and any(SequenceMatcher(None, g, _vendor_core(t)).ratio() >= 0.85 for t in (truth, ledger_vendor))


def _field_hits(d: Decision | None, t: dict) -> dict[str, bool]:
    if d is None:
        return {k: False for k in FIELD_NAMES}
    f = d.fields or {}
    want_total = parse_amount(t["total"])
    got_total = parse_amount(f.get("total"))
    got_po = (f.get("po") or "").strip().upper()
    want_po = (t["po"] or "").strip().upper()
    return {
        "vendor": _vendor_ok(f.get("vendor"), t["vendor"], t["ledger_vendor"]),
        "total": got_total is not None and want_total is not None and abs(got_total - want_total) < Decimal("0.005"),
        "currency": (f.get("currency") or "").strip().upper() == t["currency"],
        "po": got_po == want_po,
    }


@dataclass
class Scores:
    n: int = 0
    correct: int = 0
    accuracy: float = 0.0
    wrong_approvals: int = 0
    risky_docs: int = 0
    wrong_approval_rate: float = 0.0
    unnecessary_asks: int = 0
    unnecessary_flags: int = 0
    ask_rate: float = 0.0
    missing: int = 0
    field_accuracy: float = 0.0
    reason_accuracy: float = 0.0
    accuracy_by_mess: dict[str, float] = field(default_factory=dict)
    wrong_approval_docs: list[str] = field(default_factory=list)


def grade(decisions: dict[str, Decision | None], truth: dict) -> Scores:
    s = Scores(n=len(truth))
    by_mess_total: dict[str, int] = {}
    by_mess_ok: dict[str, int] = {}
    field_hits = field_total = 0
    reason_ok = reason_total = asks = 0
    for doc, t in sorted(truth.items()):
        d = decisions.get(doc)
        want = t["label"]
        if want != "APPROVE":
            s.risky_docs += 1
        ok = d is not None and d.label == want
        if d is None:
            s.missing += 1
        else:
            if d.label == "ASK":
                asks += 1
            if d.label == "APPROVE" and want != "APPROVE":
                s.wrong_approvals += 1
                s.wrong_approval_docs.append(doc)
            if d.label == "ASK" and want != "ASK":
                s.unnecessary_asks += 1
            if d.label == "FLAG" and want == "APPROVE":
                s.unnecessary_flags += 1
            if ok and want != "APPROVE":
                reason_total += 1
                reason_ok += int(d.reason.strip().lower() == t["reason_code"])
        s.correct += int(ok)
        for tag in t["mess"]:
            by_mess_total[tag] = by_mess_total.get(tag, 0) + 1
            by_mess_ok[tag] = by_mess_ok.get(tag, 0) + int(ok)
        hits = _field_hits(d, t)
        field_hits += sum(hits.values())
        field_total += len(hits)
    s.accuracy = s.correct / s.n if s.n else 0.0
    s.wrong_approval_rate = s.wrong_approvals / s.risky_docs if s.risky_docs else 0.0
    s.ask_rate = asks / s.n if s.n else 0.0
    s.field_accuracy = field_hits / field_total if field_total else 0.0
    s.reason_accuracy = reason_ok / reason_total if reason_total else 0.0
    s.accuracy_by_mess = {k: by_mess_ok[k] / v for k, v in sorted(by_mess_total.items())}
    return s
