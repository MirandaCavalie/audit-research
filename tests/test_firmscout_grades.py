from __future__ import annotations

import pytest

from firm_scout.evidence.models import Grade
from firm_scout.grades import meets, strongest_grade, weakest_grade


def test_grade_aggregation_uses_weakest_required_claim() -> None:
    # Alphabetically min(["A", "D"]) is "A" — the exact inversion of the rule.
    assert weakest_grade(["A", "D"]) is Grade.D
    assert weakest_grade(["D", "A"]) is Grade.D
    assert weakest_grade(["A", "B"]) is Grade.B
    assert weakest_grade(["C", "B", "A"]) is Grade.C
    assert weakest_grade(["A"]) is Grade.A
    assert min(["A", "D"]) == "A"  # what a naive implementation would return
    assert weakest_grade(["A", "D"]).value != min(["A", "D"])
    assert strongest_grade(["A", "D"]) is Grade.A


def test_grade_thresholds_are_rank_based() -> None:
    assert meets("A", "B") and not meets("B", "A")
    assert meets("A", "A")
    with pytest.raises(ValueError):
        weakest_grade([])
