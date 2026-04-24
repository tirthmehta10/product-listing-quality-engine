from typing import Iterable, Optional


def apply_hard_fail_caps(score: int, caps: Iterable[Optional[int]]) -> int:
    active_caps = [cap for cap in caps if cap is not None]
    if not active_caps:
        return score
    return min(score, min(active_caps))


def grade_for_score(score: int) -> str:
    if score >= 90:
        return "A"
    if score >= 80:
        return "B"
    if score >= 70:
        return "C"
    if score >= 60:
        return "D"
    return "F"

