
"""Hard limits for tokens, USD, wall-clock time, and replans."""

from __future__ import annotations

import math
import threading
import time
from typing import NamedTuple

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PrivateAttr,
    field_validator,
)


class BudgetStatus(NamedTuple):
    """Current budget utilization."""

    usd_remaining: float
    tokens_remaining: int
    seconds_remaining: float
    replans_remaining: int


class BudgetSnapshot(BaseModel):
    """Immutable-style snapshot of budget utilization."""

    model_config = ConfigDict(frozen=True)

    usd_spent: float
    tokens_spent: int
    seconds_elapsed: float
    replans_used: int

    usd_remaining: float
    tokens_remaining: int
    seconds_remaining: float
    replans_remaining: int

    utilization: dict[str, float]
    exceeded_limits: list[str]


class Budget(BaseModel):
    """Thread-safe execution budget with hard resource limits."""

    model_config = ConfigDict(
        validate_assignment=True,
        allow_inf_nan=False,
        extra="forbid",
    )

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
    _started_at: float = PrivateAttr(
        default_factory=time.monotonic
    )
    _lock: threading.RLock = PrivateAttr(
        default_factory=threading.RLock
    )

    @field_validator("spent_usd", "max_usd", "max_seconds")
    @classmethod
    def validate_finite_values(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Budget values must be finite.")
        return value

    @property
    def elapsed(self) -> float:
        """Return elapsed wall-clock time in seconds."""
        return max(0.0, time.monotonic() - self._started_at)

    @property
    def remaining(self) -> BudgetStatus:
        """Return remaining resources."""
        with self._lock:
            return BudgetStatus(
                usd_remaining=max(
                    0.0, self.max_usd - self.spent_usd
                ),
                tokens_remaining=max(
                    0, self.max_tokens - self.spent_tokens
                ),
                seconds_remaining=max(
                    0.0, self.max_seconds - self.elapsed
                ),
                replans_remaining=max(
                    0, self.max_replans - self.replans
                ),
            )

    @property
    def exceeded_limits(self) -> list[str]:
        """Return all exceeded budget limits."""
        with self._lock:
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

    @property
    def utilization(self) -> dict[str, float]:
        """Return resource utilization as percentages."""
        with self._lock:
            return {
                "usd": min(100.0, self.spent_usd / self.max_usd * 100),
                "tokens": min(
                    100.0,
                    self.spent_tokens / self.max_tokens * 100,
                ),
                "time": min(
                    100.0,
                    self.elapsed / self.max_seconds * 100,
                ),
                "replans": (
                    100.0 * self.replans / self.max_replans
                    if self.max_replans else (
                        100.0 if self.replans else 0.0
                    )
                ),
            }

    def charge(self, usd: float = 0.0, tokens: int = 0) -> None:
        """Atomically record resource consumption."""
        if not math.isfinite(usd) or usd < 0:
            raise ValueError("USD charge must be finite and non-negative.")

        if isinstance(tokens, bool) or not isinstance(tokens, int):
            raise TypeError("Token charge must be an integer.")

        if tokens < 0:
            raise ValueError("Token charge cannot be negative.")

        with self._lock:
            self.raise_if_exceeded()

            if self.spent_usd + usd > self.max_usd:
                raise RuntimeError("USD budget would be exceeded.")

            if self.spent_tokens + tokens > self.max_tokens:
                raise RuntimeError("Token budget would be exceeded.")

            self.spent_usd += usd
            self.spent_tokens += tokens

    def record_replan(self) -> None:
        """Record a planning retry."""
        with self._lock:
            self.raise_if_exceeded()

            if self.replans >= self.max_replans:
                raise RuntimeError("Replan budget exhausted.")

            self.replans += 1

    def ok(self) -> bool:
        """Check whether execution remains within budget."""
        return not self.exceeded_limits

    def raise_if_exceeded(self) -> None:
        """Raise when any resource limit is exhausted."""
        exceeded = self.exceeded_limits

        if exceeded:
            raise RuntimeError(
                f"Execution budget exceeded: {', '.join(exceeded)}"
            )

    def snapshot(self) -> BudgetSnapshot:
        """Return a structured view of current budget state."""
        with self._lock:
            remaining = self.remaining

            return BudgetSnapshot(
                usd_spent=self.spent_usd,
                tokens_spent=self.spent_tokens,
                seconds_elapsed=self.elapsed,
                replans_used=self.replans,
                usd_remaining=remaining.usd_remaining,
                tokens_remaining=remaining.tokens_remaining,
                seconds_remaining=remaining.seconds_remaining,
                replans_remaining=remaining.replans_remaining,
                utilization=self.utilization,
                exceeded_limits=self.exceeded_limits,
            )

    def reset(self) -> None:
        """Reset counters and restart the execution timer."""
        with self._lock:
            self.spent_usd = 0.0
            self.spent_tokens = 0
            self.replans = 0
            self._started_at = time.monotonic()
