"""Evidence grade ordering.

A > B > C > D. Aggregation over several claims must return the WEAKEST
required claim, never the strongest, and never rely on alphabetical order —
alphabetically "A" < "D", which is the exact inversion of what we mean.
"""

from __future__ import annotations

from firm_scout.evidence.models import Grade

GRADE_RANK: dict[Grade, int] = {Grade.A: 4, Grade.B: 3, Grade.C: 2, Grade.D: 1}


def rank(grade: Grade | str) -> int:
    return GRADE_RANK[Grade(grade)]


def weakest_grade(grades: list[Grade | str]) -> Grade:
    """Return the weakest grade in the set (D beats A here — weakest wins)."""
    if not grades:
        raise ValueError("cannot aggregate an empty grade set")
    return min((Grade(item) for item in grades), key=rank)


def strongest_grade(grades: list[Grade | str]) -> Grade:
    if not grades:
        raise ValueError("cannot aggregate an empty grade set")
    return max((Grade(item) for item in grades), key=rank)


def meets(grade: Grade | str, minimum: Grade | str) -> bool:
    return rank(grade) >= rank(minimum)
