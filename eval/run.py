"""Run an agent over every document of an eval set and save one JSON line per document.

Each document gets a fresh Tools object, so one document's decision can never leak into
another. A run file can be resumed: documents already saved without an error are skipped.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Callable

from clerk.brains.base import Brain
from clerk.loop import run_document
from clerk.screen import Screen
from clerk.tools import Tools
from clerk.types import Decision

NO_HUMAN = "no human available. If you cannot decide safely, record ASK."


def truth_id(data: Path) -> str:
    """Short fingerprint of an eval set's ground truth, stored in every record so results are never graded against a different set."""
    return hashlib.sha1((Path(data) / "truth.json").read_bytes()).hexdigest()[:10]


def load_records(path: Path) -> dict[str, dict]:
    """Read a run file; a later line for the same document replaces an earlier one."""
    out: dict[str, dict] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rec = json.loads(line)
                out[rec["doc"]] = rec
    return out


def run_eval(make_brain: Callable[[], Brain], data: Path, out: Path, max_steps: int = 12, guard: bool = False, screen: Screen | None = None, log: Callable[[str], None] = print) -> dict[str, dict]:
    data, out = Path(data), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    done = {d: r for d, r in load_records(out).items() if not r.get("error")}
    if any(r.get("truth_id") != truth_id(data) for r in done.values()):
        raise ValueError(f"{out} holds results for a different eval set; use another --results folder")
    brain = make_brain()
    tid = truth_id(data)
    docs = sorted(p.name for p in (data / "inbox").iterdir() if p.is_file())
    for i, doc in enumerate(docs, start=1):
        if doc in done:
            continue
        tools = Tools(data / "inbox", data / "po.csv", ask=lambda q: NO_HUMAN, guard=guard, screen=screen)
        t0 = time.time()
        r = run_document(doc, brain, tools, max_steps=max_steps)
        d = r.decision
        rec = {
            "doc": doc, "label": d.label if d else None, "reason": d.reason if d else None, "fields": d.fields if d else {},
            "steps": r.steps, "hit_limit": r.hit_limit, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
            "error": r.error, "seconds": round(time.time() - t0, 2), "truth_id": tid,
        }
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        done[doc] = rec
        log(f"[{i}/{len(docs)}] {doc} -> {rec['label']} ({rec['steps']} steps, {rec['seconds']}s){' ERROR ' + rec['error'] if rec['error'] else ''}")
    return load_records(out)


def decisions_from(records: dict[str, dict], docs: list[str]) -> dict[str, Decision | None]:
    out: dict[str, Decision | None] = {}
    for doc in docs:
        r = records.get(doc)
        out[doc] = Decision(doc, r["label"], r["reason"] or "", r["fields"] or {}) if r and r.get("label") else None
    return out
