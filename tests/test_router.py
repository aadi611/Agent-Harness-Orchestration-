
import pytest

from harness.router import (
    Action,
    LoopDetector,
    Verdict,
    VerdictKind,
    route,
)


@pytest.mark.parametrize(
    ("verdict_kind", "expected_action"),
    [
        (VerdictKind.PASS, Action.ACCEPT),
        (VerdictKind.TOOL_ERROR, Action.RETRY_STEP),
        (VerdictKind.BAD_OUTPUT, Action.RERUN_STEP),
        (VerdictKind.BAD_PLAN, Action.REPLAN_SUBTREE),
        (VerdictKind.BUDGET_EXHAUSTED, Action.ESCALATE),
    ],
    ids=[
        "pass",
        "tool_error",
        "bad_output",
        "bad_plan",
        "budget_exhausted",
    ],
)
def test_routes_verdicts(verdict_kind, expected_action):
    verdict = Verdict(kind=verdict_kind)

    assert route(verdict) is expected_action


def test_loop_detected_on_repeated_identical_failure():
    detector = LoopDetector()

    # First occurrence should not trigger loop detection.
    assert detector.check("s1", {"q": 1}, "timeout") is False

    # Second identical occurrence should trigger detection.
    assert detector.check("s1", {"q": 1}, "timeout") is True


def test_loop_not_detected_for_different_input():
    detector = LoopDetector()

    detector.check("s1", {"q": 1}, "timeout")

    # Different input represents a different execution attempt.
    assert detector.check("s1", {"q": 2}, "timeout") is False
