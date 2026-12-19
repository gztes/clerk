"""Shared types. Kept tiny: everything else imports from here."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

LABELS = ("APPROVE", "FLAG", "ASK")
Label = Literal["APPROVE", "FLAG", "ASK"]


@dataclass
class Decision:
    doc: str
    label: str
    reason: str
    fields: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.label not in LABELS:
            raise ValueError(f"label must be one of {LABELS}, got {self.label!r}")


@dataclass
class Step:
    kind: Literal["tool_call", "final"]
    tool_name: str | None = None
    tool_args: dict | None = None
    tool_call_id: str | None = None
    text: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass
class RunResult:
    doc: str
    decision: Decision | None
    steps: int
    hit_limit: bool
    input_tokens: int = 0
    output_tokens: int = 0
    error: str | None = None
