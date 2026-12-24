
import pytest

from harness.budget import Budget


@pytest.mark.parametrize(
    ("budget_factory", "action"),
    [
        pytest.param(
            lambda: Budget(max_usd=1.0),
            lambda budget: budget.charge(usd=1.0),
            id="usd_limit_exceeded",
        ),
        pytest.param(
            lambda: Budget(max_replans=1),
            lambda budget: budget.record_replan(),
            id="replan_limit_exceeded",
        ),
    ],
)
def test_budget_enforces_limits(budget_factory, action):
    budget = budget_factory()

    assert budget.ok()

    action(budget)

    assert not budget.ok()
