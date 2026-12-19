import pytest

from clerk.types import Decision


def test_decision_rejects_unknown_label():
    with pytest.raises(ValueError):
        Decision(doc="a", label="MAYBE", reason="", fields={})


def test_decision_accepts_known_labels():
    for label in ("APPROVE", "FLAG", "ASK"):
        assert Decision(doc="a", label=label, reason="r").label == label
