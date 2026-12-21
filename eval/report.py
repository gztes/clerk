"""Turn run files into the markdown tables the README quotes. Wrong approvals come first."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from statistics import mean

from clerk.types import Decision
from eval.grade import Scores, grade
from eval.run import decisions_from, load_records


@dataclass
class ModelSummary:
    tag: str
    scores: list[Scores]
    records: list[dict[str, dict]]


def summarize(tag: str, run_files: list[Path], truth: dict, tid: str | None = None) -> ModelSummary:
    docs = sorted(truth)
    scores, recs = [], []
    for f in sorted(run_files):
        r = load_records(f)
        if tid is not None and any(rec.get("truth_id") != tid for rec in r.values()):
            raise ValueError(f"{f} was produced for a different eval set than the truth file it is being graded against")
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
    out = ["## Results", "", "Cells show the mean across runs, with (min-max) when runs differ. The run count is in the Model column.", ""]
    head = "| Model | Wrong approvals | Decision accuracy | Ask rate | Unnecessary asks | Unnecessary flags | Field accuracy | Step-limit failures | Errors | Mean steps | Mean tokens in+out |"
    out += [head, "|" + "---|" * 11]
    for s in summaries:
        wa = [x.wrong_approvals for x in s.scores]
        rate = [100 * x.wrong_approval_rate for x in s.scores]
        hit = [sum(1 for r in run.values() if r["hit_limit"]) for run in s.records]
        err = [sum(1 for r in run.values() if r["error"]) for run in s.records]
        toks = [a + b for a, b in zip(_rec_stat(s, "input_tokens"), _rec_stat(s, "output_tokens"))]
        out.append(
            f"| {s.tag} ({len(s.scores)} run{'s' if len(s.scores) != 1 else ''}) | {_span(wa, '{:.1f}')} ({_span(rate, '{:.0f}')}% of risky docs) | {_span([100 * x.accuracy for x in s.scores], '{:.0f}')}% "
            f"| {_span([100 * x.ask_rate for x in s.scores], '{:.0f}')}% "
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


def baselines(truth: dict) -> dict[str, Scores]:
    """Scores of two trivial agents, so the headline numbers have something to be read against."""
    return {label: grade({d: Decision(d, label, "baseline") for d in truth}, truth) for label in ("APPROVE", "ASK")}


def render_baselines(truth: dict) -> str:
    out = ["", "### Reference points (no model)", "", "| Agent | Wrong approvals | Decision accuracy | Ask rate |", "|---|---|---|---|"]
    for label, name in (("APPROVE", "always approve"), ("ASK", "always ask a human")):
        sc = baselines(truth)[label]
        out.append(f"| {name} | {sc.wrong_approvals} ({100 * sc.wrong_approval_rate:.0f}% of risky docs) | {100 * sc.accuracy:.0f}% | {100 * sc.ask_rate:.0f}% |")
    return "\n".join(out) + "\n"


def collect(results_dir: Path, truth_path: Path) -> list[ModelSummary]:
    """Group results/<tag>-run<k>.jsonl files by tag."""
    truth = json.loads(Path(truth_path).read_text(encoding="utf-8"))
    groups: dict[str, list[Path]] = {}
    for f in sorted(Path(results_dir).glob("*-run*.jsonl")):
        groups.setdefault(f.name.rsplit("-run", 1)[0], []).append(f)
    from eval.run import truth_id

    tid = truth_id(Path(truth_path).parent)
    return [summarize(tag, files, truth, tid) for tag, files in groups.items()]
