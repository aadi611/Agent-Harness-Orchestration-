
"""Checkpoint management for resumable, replayable, and forkable runs."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from harness.state import State


class CheckpointError(Exception):
    """Base exception for checkpoint operations."""


class RunNotFoundError(CheckpointError):
    """Raised when a requested run does not exist."""


class CheckpointNotFoundError(CheckpointError):
    """Raised when a requested checkpoint does not exist."""


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Immutable checkpoint metadata and serialized state."""

    run_id: str
    index: int
    state_json: str
    created_at: float

    def restore(self) -> State:
        """Reconstruct state from the checkpoint."""
        return State.model_validate_json(self.state_json)


class Checkpointer(ABC):
    """Interface for checkpoint storage backends."""

    @abstractmethod
    def save(self, run_id: str, state: State) -> int:
        """Persist a checkpoint and return its index."""

    @abstractmethod
    def load(self, run_id: str, index: int = -1) -> State:
        """Restore a checkpoint."""

    @abstractmethod
    def list_checkpoints(self, run_id: str) -> list[Checkpoint]:
        """Return available checkpoints for a run."""

    @abstractmethod
    def delete_run(self, run_id: str) -> None:
        """Delete all checkpoints belonging to a run."""

    def latest(self, run_id: str) -> State:
        """Restore the most recent checkpoint."""
        return self.load(run_id, index=-1)

    def fork(
        self,
        source_run_id: str,
        checkpoint_index: int = -1,
        new_run_id: str | None = None,
    ) -> str:
        """Create an independent run starting from an existing checkpoint."""
        state = self.load(source_run_id, checkpoint_index)

        forked_run_id = new_run_id or str(uuid4())
        self.save(forked_run_id, state)

        return forked_run_id

    def replay(self, run_id: str) -> list[State]:
        """Restore all states in checkpoint order."""
        return [
            checkpoint.restore()
            for checkpoint in self.list_checkpoints(run_id)
        ]


class InMemoryCheckpointer(Checkpointer):
    """In-memory checkpoint storage for development and testing."""

    def __init__(self) -> None:
        self._runs: dict[str, list[Checkpoint]] = {}

    @staticmethod
    def _validate_run_id(run_id: str) -> None:
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id must be a non-empty string.")

    def save(self, run_id: str, state: State) -> int:
        """Save a new immutable checkpoint."""
        self._validate_run_id(run_id)

        if not isinstance(state, State):
            raise TypeError("state must be an instance of State.")

        checkpoints = self._runs.setdefault(run_id, [])
        index = len(checkpoints)

        checkpoint = Checkpoint(
            run_id=run_id,
            index=index,
            state_json=state.model_dump_json(),
            created_at=time.time(),
        )

        checkpoints.append(checkpoint)
        return index

    def load(self, run_id: str, index: int = -1) -> State:
        """Load a checkpoint by index."""
        self._validate_run_id(run_id)

        checkpoints = self._runs.get(run_id)

        if not checkpoints:
            raise RunNotFoundError(
                f"No checkpoints found for run '{run_id}'."
            )

        if index < 0:
            index += len(checkpoints)

        if not 0 <= index < len(checkpoints):
            raise CheckpointNotFoundError(
                f"Checkpoint index {index} does not exist "
                f"for run '{run_id}'."
            )

        return checkpoints[index].restore()

    def list_checkpoints(self, run_id: str) -> list[Checkpoint]:
        """List all checkpoints for a run."""
        self._validate_run_id(run_id)

        if run_id not in self._runs:
            raise RunNotFoundError(
                f"No checkpoints found for run '{run_id}'."
            )

        return list(self._runs[run_id])

    def delete_run(self, run_id: str) -> None:
        """Remove all checkpoints associated with a run."""
        self._validate_run_id(run_id)

        if run_id not in self._runs:
            raise RunNotFoundError(
                f"No checkpoints found for run '{run_id}'."
            )

        del self._runs[run_id]
