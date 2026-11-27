
"""Hard limits for tokens, USD, wall-clock time, and replans."""

from __future__ import annotations

import time
from typing import NamedTuple

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, field_validator


class BudgetStatus(NamedTuple):
    """Current budget utilization."""

    usd_remaining: float
    tokens_remaining: int
    seconds_remaining: float
    replans_remaining: int


class Budget(BaseModel):
    """Track and enforce execution budgets."""

    model_config = ConfigDict(validate_assignment=True)

    # Hard limits
    max_usd: float = Field(default=2.00, gt=0)
    max_tokens: int = Field(default=400_000, gt=0)
    max_seconds: float = Field(default=300.0, gt=0)
    max_replans: int = Field(default=2, ge=0)

    # Usage counters
    spent_usd: float = Field(default=0.0, ge=0)
    spent_tokens: int = Field(default=0, ge=0)
    replans: int = Field(default=0, ge=0)

    # Internal runtime state
    _started_at: float = PrivateAttr(default_factory=time.monotonic)

    @field_validator("spent_usd")
    @classmethod
    def validate_spent_usd(cls, value: float) -> float:
        if not value >= 0:
            raise ValueError("spent_usd cannot be negative")
        return value

    @property
    def elapsed(self) -> float:
        """Return elapsed wall-clock time in seconds."""
        return time.monotonic() - self._started_at

    @property
    def remaining(self) -> BudgetStatus:
        """Return remaining resources."""
        return BudgetStatus(
            usd_remaining=max(0.0, self.max_usd - self.spent_usd),
            tokens_remaining=max(0, self.max_tokens - self.spent_tokens),
            seconds_remaining=max(0.0, self.max_seconds - self.elapsed),
            replans_remaining=max(0, self.max_replans - self.replans),
        )

    @property
    def exceeded_limits(self) -> list[str]:
        """Return all currently exceeded budget limits."""
        exceeded = []

        if self.spent_usd >= self.max_usd:
            exceeded.append("usd")

        if self.spent_tokens >= self.max_tokens:
            exceeded.append("tokens")

        if self.elapsed >= self.max_seconds:
            exceeded.append("time")

        if self.replans > self.max_replans:
            exceeded.append("replans")

        return exceeded

    def charge(self, usd: float = 0.0, tokens: int = 0) -> None:
        """Record resource consumption."""
        if usd < 0 or tokens < 0:
            raise ValueError("Charges cannot be negative.")

        self.spent_usd += usd
        self.spent_tokens += tokens

    def record_replan(self) -> None:
        """Record a planning retry."""
        self.replans += 1

    def ok(self) -> bool:
        """Check whether execution remains within budget."""
        return not self.exceeded_limits

    def raise_if_exceeded(self) -> None:
        """Raise an exception when any budget limit is exceeded."""
        exceeded = self.exceeded_limits

        if exceeded:
            raise RuntimeError(
                f"Execution budget exceeded: {', '.join(exceeded)}"
            )

    def reset(self) -> None:
        """Reset usage counters and restart the execution timer."""
        self.spent_usd = 0.0
        self.spent_tokens = 0
        self.replans = 0
        self._started_at = time.monotonic()
