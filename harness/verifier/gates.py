
"""Tier 1: Cheap, deterministic validation gates executed before LLM judges."""

from __future__ import annotations

import json
import math
from typing import Any, Sequence

from harness.router import Verdict, VerdictKind


DEFAULT_TOLERANCE = 1e-6


def schema_gate(
    output: Any,
    required_keys: Sequence[str],
) -> bool:
    """Validate that output is a dictionary containing all required keys."""
    if not isinstance(output, dict):
        return False

    return all(key in output for key in required_keys)


def quote_gate(
    quote: str,
    source_text: str,
) -> bool:
    """Validate that a quoted span exists in the original source."""
    return quote in source_text


def recompute_gate(
    claimed: float,
    recomputed: float,
    tolerance: float = DEFAULT_TOLERANCE,
) -> bool:
    """Validate a numerical claim against its recomputed value."""
    if tolerance < 0:
        raise ValueError("tolerance must be non-negative")

    if not all(math.isfinite(value) for value in (claimed, recomputed)):
        return False

    return math.isclose(
        claimed,
        recomputed,
        rel_tol=0.0,
        abs_tol=tolerance,
    )


def run_gates(
    output: Any,
    required_keys: Sequence[str] | None = None,
) -> Verdict:
    """Execute deterministic validation gates and return the first failure."""

    if required_keys is not None and not schema_gate(output, required_keys):
        return Verdict(
            kind=VerdictKind.BAD_OUTPUT,
            critique=(
                "Output must be an object containing required keys: "
                f"{json.dumps(list(required_keys))}"
            ),
        )

    return Verdict(kind=VerdictKind.PASS)
