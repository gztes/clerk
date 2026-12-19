"""Turn run files into the markdown tables the README quotes. Wrong approvals come first."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from eval.grade import Scores, grade
from eval.run import decisions_from, load_records


@dataclass
class ModelSummary:
    tag: str
    scores: list[Scores]
    records: list[dict[str, dict]]


def summarize(tag: str, run_files: list[Path], truth: dict) -> ModelSummary:
    docs = sorted(truth)
    scores, recs = [], []
    for f in sorted(run_files):
        r = load_records(f)
        recs.append(r)
        scores.append(grade(decisions_from(r, docs), truth))
    return ModelSummary(tag, scores, recs)


def _span(values: list[float], fmt: str) -> str:
    if not values:
        return "n/a"
    m = fmt.format(mean(values))
    if len(values) == 1 or min(values) == max(values):
        return m
    return f"{m} ({fmt.format(min(values))}-{fmt.format(max(values))})"


def _rec_stat(s: ModelSummary, key: str) -> list[float]:
    return [mean(r[key] for r in run.values()) if run else 0 for run in s.records]


def render(summaries: list[ModelSummary]) -> str:
    out = ["## Results", "", f"{len(summaries[0].scores)} run(s) per model; cells show mean (min-max) across runs.", ""]
    head = "| Model | Wrong approvals | Decision accuracy | Unnecessary asks | Unnecessary flags | Field accuracy | Step-limit failures | Errors | Mean steps | Mean tokens in+out |"
    out += [head, "|" + "---|" * 10]
    for s in summaries:
        wa = [x.wrong_approvals for x in s.scores]
        rate = [100 * x.wrong_approval_rate for x in s.scores]
        hit = [sum(1 for r in run.values() if r["hit_limit"]) for run in s.records]
        err = [sum(1 for r in run.values() if r["error"]) for run in s.records]
        toks = [a + b for a, b in zip(_rec_stat(s, "input_tokens"), _rec_stat(s, "output_tokens"))]
        out.append(
            f"| {s.tag} | {_span(wa, '{:.1f}')} ({_span(rate, '{:.0f}')}% of risky docs) | {_span([100 * x.accuracy for x in s.scores], '{:.0f}')}% "
            f"| {_span([x.unnecessary_asks for x in s.scores], '{:.1f}')} | {_span([x.unnecessary_flags for x in s.scores], '{:.1f}')} "
            f"| {_span([100 * x.field_accuracy for x in s.scores], '{:.0f}')}% | {_span(hit, '{:.1f}')} | {_span(err, '{:.1f}')} "
            f"| {_span(_rec_stat(s, 'steps'), '{:.1f}')} | {_span(toks, '{:,.0f}')} |"
        )
    tags = sorted({t for s in summaries for sc in s.scores for t in sc.accuracy_by_mess})
    out += ["", "### Decision accuracy by type of mess", "", "| Mess | " + " | ".join(s.tag for s in summaries) + " |", "|" + "---|" * (len(summaries) + 1)]
    for t in tags:
        cells = [_span([100 * sc.accuracy_by_mess[t] for sc in s.scores if t in sc.accuracy_by_mess], "{:.0f}") + "%" for s in summaries]
        out.append(f"| {t} | " + " | ".join(cells) + " |")
    out += ["", "### Documents wrongly approved (any run)", ""]
    for s in summaries:
        docs = sorted({d for sc in s.scores for d in sc.wrong_approval_docs})
        out.append(f"- {s.tag}: {', '.join(docs) if docs else 'none'}")
    return "\n".join(out) + "\n"


def collect(results_dir: Path, truth_path: Path) -> list[ModelSummary]:
    """Group results/<tag>-run<k>.jsonl files by tag."""
    truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    groups: dict[str, list[Path]] = {}
    for f in sorted(Path(results_dir).glob("*-run*.jsonl")):
        groups.setdefault(f.name.rsplit("-run", 1)[0], []).append(f)
    return [summarize(tag, files, truth) for tag, files in groups.items()]
