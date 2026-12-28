"""clerk run | gen | eval | report"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from clerk.brains.base import Brain
from clerk.loop import run_document
from clerk.tools import Tools

NO_HUMAN = "no human available. If you cannot decide safely, record ASK."
DEFAULT_MODEL = {"native": "claude-haiku-5-5", "local": "qwen3:8b", "text": "qwen3:8b"}


def make_brain(kind: str, model: str | None, prompt: str = "base") -> Brain:
    brain = _make_brain(kind, model, prompt)
    if prompt == "hardened":
        from clerk.tools import HARDENED_TOOL_SCHEMAS

        brain.tool_schemas = HARDENED_TOOL_SCHEMAS
    return brain


def _make_brain(kind: str, model: str | None, prompt: str) -> Brain:
    from clerk.prompts import PROMPTS

    model = model or DEFAULT_MODEL[kind]
    system = PROMPTS[prompt]
    if kind == "native":
        if not os.environ.get("ANTHROPIC_API_KEY"):
            sys.exit("error: set ANTHROPIC_API_KEY to use the native (Claude) brain")
        from clerk.brains.native import NativeBrain

        return NativeBrain(model=model, system=system)
    if kind == "local":
        from clerk.brains.local import LocalBrain

        return LocalBrain(model=model, system=system)
    from clerk.brains.local import ollama_complete
    from clerk.brains.text import TextBrain

    return TextBrain(ollama_complete(model=model), name=f"{model}+text", system=system)


GUARDED = ("guarded", "screened")


def make_screen(kind: str, model: str | None, prompt: str):
    """The screening call uses the same model as the agent. None unless the setup asks for it."""
    if prompt != "screened":
        return None
    from clerk.screen import Screen

    model = model or DEFAULT_MODEL[kind]
    if kind == "native":
        from clerk.brains.native import anthropic_complete

        return Screen(anthropic_complete(model=model))
    from clerk.brains.local import ollama_complete

    return Screen(ollama_complete(model=model))


def tag_for(kind: str, model: str | None, prompt: str = "base", seed: int | None = None) -> str:
    model = model or DEFAULT_MODEL[kind]
    tag = model + ("-text" if kind == "text" else "") + ("" if prompt == "base" else f"-{prompt}")
    return tag.replace(":", "_").replace("/", "_")


def format_line(doc: str, r) -> str:
    d = r.decision
    if d is None:
        why = r.error or ("step limit" if r.hit_limit else "no decision")
        return f"{doc:<14} -> NO DECISION ({why})"
    f = d.fields
    amount = f"{f.get('currency', '')} {f.get('total', '')}".strip()
    return f"{doc:<14} {f.get('vendor', '?'):<28} {amount:<14} {f.get('po') or 'no PO':<9} -> {d.label} ({d.reason})"


def cmd_run(a) -> None:
    inbox = Path(a.inbox)
    ask = (lambda q: NO_HUMAN) if a.auto else (lambda q: input(f"\n[agent asks] {q}\n> "))
    brain = make_brain(a.brain, a.model, a.prompt)
    screen = make_screen(a.brain, a.model, a.prompt)
    for doc in sorted(p.name for p in inbox.iterdir() if p.is_file()):
        tools = Tools(inbox, Path(a.ledger), ask=ask, guard=a.prompt in GUARDED, screen=screen)
        print(format_line(doc, run_document(doc, brain, tools, max_steps=a.max_steps)))


def _data_dir(a) -> Path:
    from eval.generate import generate

    data = Path(a.data) if a.data else Path("data") / f"seed{a.seed}-n{a.n}{'' if a.wording == 'standard' else '-' + a.wording}"
    if not (data / "truth.json").exists():
        generate(a.seed, a.n, data, a.wording)
    return data


def cmd_gen(a) -> None:
    from eval.generate import generate

    generate(a.seed, a.n, Path(a.out), a.wording)
    print(f"wrote {a.n} documents to {a.out}")


def cmd_eval(a) -> None:
    from eval.run import run_eval

    data = _data_dir(a)
    tag = a.tag or tag_for(a.brain, a.model, a.prompt)
    results = Path(a.results)
    for k in range(1, a.runs + 1):
        print(f"== {tag} run {k}/{a.runs} ==")
        run_eval(lambda: make_brain(a.brain, a.model, a.prompt), data, results / f"{tag}-run{k}.jsonl", max_steps=a.max_steps, guard=a.prompt in GUARDED, screen=make_screen(a.brain, a.model, a.prompt))
    cmd_report(a)


def cmd_report(a) -> None:
    from eval.report import collect, render

    data = _data_dir(a)
    summaries = collect(Path(a.results), data / "truth.json")
    if not summaries:
        sys.exit("no result files found")
    import json

    from eval.report import render_baselines

    text = render(summaries) + render_baselines(json.loads((data / "truth.json").read_text(encoding="utf-8")))
    print(text)
    Path(a.results).mkdir(exist_ok=True)
    (Path(a.results) / "SUMMARY.md").write_text(text, encoding="utf-8")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="clerk", description="Invoice-reconciliation agent and its eval")
    sub = p.add_subparsers(dest="cmd", required=True)

    def brain_args(sp):
        sp.add_argument("--brain", choices=["native", "local", "text"], default="native")
        sp.add_argument("--model", default=None)
        sp.add_argument("--max-steps", type=int, default=12)
        sp.add_argument("--prompt", choices=["base", "hardened", "guarded", "screened"], default="base")

    def wording_arg(sp):
        sp.add_argument("--wording", choices=["standard", "heldout"], default="standard", help="heldout: injection texts the prompts were not written against, plus harmless notes")

    def data_args(sp):
        sp.add_argument("--seed", type=int, default=1)
        sp.add_argument("--n", type=int, default=60)
        sp.add_argument("--data", default=None, help="eval set folder (default data/seed<seed>-n<n>)")
        sp.add_argument("--results", default="results")
        wording_arg(sp)

    r = sub.add_parser("run", help="process every document in a folder")
    r.add_argument("inbox")
    r.add_argument("--ledger", required=True)
    r.add_argument("--auto", action="store_true", help="no human: ask_human returns a fixed reply")
    brain_args(r)
    r.set_defaults(fn=cmd_run)

    g = sub.add_parser("gen", help="generate a synthetic eval set")
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--n", type=int, default=60)
    g.add_argument("--out", required=True)
    wording_arg(g)
    g.set_defaults(fn=cmd_gen)

    e = sub.add_parser("eval", help="run the eval, then print the report")
    brain_args(e)
    data_args(e)
    e.add_argument("--runs", type=int, default=3)
    e.add_argument("--tag", default=None)
    e.set_defaults(fn=cmd_eval)

    rp = sub.add_parser("report", help="render the results table from saved runs")
    data_args(rp)
    rp.set_defaults(fn=cmd_report)

    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
