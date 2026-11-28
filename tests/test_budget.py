
import pytest

from harness.budget import Budget


@pytest.mark.parametrize(
    ("limit", "action", "expected"),
    [
        (1.0, lambda budget: budget.charge(usd=1.0), False),
        (1, lambda budget: budget.record_replan(), False),
    ],
    ids=["usd_limit_exceeded", "replan_limit_exceeded"],
)
def test_budget_enforces_limits(limit, action, expected):
    if isinstance(limit, float):
        budget = Budget(max_usd=limit)
    else:
        budget = Budget(max_replans=limit)

    assert budget.ok()

    action(budget)

    assert budget.ok() is expected
