
"""Checkpoint management for resumable, replayable, and forkable runs."""

from __future__ import annotations

import hashlib
import threading
import time

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from harness.state import State


# ---------------------------------------------------------------------
# Exceptions
# ---------------------------------------------------------------------


class CheckpointError(Exception):
    """Base exception for checkpoint operations."""


class RunNotFoundError(CheckpointError):
    """Raised when a requested run does not exist."""


class RunAlreadyExistsError(CheckpointError):
    """Raised when a fork target already exists."""


class CheckpointNotFoundError(CheckpointError):
    """Raised when a requested checkpoint does not exist."""


class CheckpointIntegrityError(CheckpointError):
    """Raised when checkpoint data fails integrity verification."""


# ---------------------------------------------------------------------
# Checkpoint model
# ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """Immutable checkpoint metadata and serialized state."""

    run_id: str
    index: int
    state_json: str
    created_at: float

    checksum: str

    parent_run_id: str | None = None
    parent_checkpoint_index: int | None = None

    def verify(self) -> None:
        """Verify serialized state integrity."""
        actual = hashlib.sha256(
            self.state_json.encode("utf-8")
        ).hexdigest()

        if actual != self.checksum:
            raise CheckpointIntegrityError(
                f"Integrity verification failed for "
                f"run '{self.run_id}', checkpoint {self.index}."
            )

    def restore(self) -> State:
        """Reconstruct state from the checkpoint."""
        self.verify()

        try:
            return State.model_validate_json(self.state_json)
        except Exception as exc:
            raise CheckpointIntegrityError(
                f"Unable to restore checkpoint "
                f"{self.index} for run '{self.run_id}'."
            ) from exc


# ---------------------------------------------------------------------
# Checkpointer interface
# ---------------------------------------------------------------------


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

    @staticmethod
    def _validate_run_id(run_id: str) -> None:
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id must be a non-empty string.")

        if run_id != run_id.strip():
            raise ValueError("run_id cannot contain surrounding whitespace.")

    @staticmethod
    def _validate_index(index: int) -> None:
        if isinstance(index, bool) or not isinstance(index, int):
            raise TypeError("Checkpoint index must be an integer.")

        if index < -1:
            raise ValueError(
                "Checkpoint index must be non-negative or -1."
            )

    def latest(self, run_id: str) -> State:
        """Restore the most recent checkpoint."""
        return self.load(run_id, index=-1)

    def fork(
        self,
        source_run_id: str,
        checkpoint_index: int = -1,
        new_run_id: str | None = None,
    ) -> str:
        """Create an independent run from an existing checkpoint."""
        self._validate_run_id(source_run_id)
        self._validate_index(checkpoint_index)

        forked_run_id = new_run_id or str(uuid4())
        self._validate_run_id(forked_run_id)

        if forked_run_id == source_run_id:
            raise ValueError("Cannot fork a run into itself.")

        state = self.load(source_run_id, checkpoint_index)

        # Backend implementations should prevent overwriting
        # an existing target run.
        self.save(forked_run_id, state)

        return forked_run_id

    def replay(self, run_id: str) -> list[State]:
        """Restore all checkpoint states in chronological order."""
        checkpoints = self.list_checkpoints(run_id)

        return [
            checkpoint.restore()
            for checkpoint in checkpoints
        ]


# ---------------------------------------------------------------------
# In-memory implementation
# ---------------------------------------------------------------------


class InMemoryCheckpointer(Checkpointer):
    """Thread-safe in-memory checkpoint storage."""

    def __init__(self) -> None:
        self._runs: dict[str, list[Checkpoint]] = {}
        self._lock = threading.RLock()

    @staticmethod
    def _serialize(state: State) -> str:
        """Serialize state into an independent snapshot."""
        if not isinstance(state, State):
            raise TypeError("state must be an instance of State.")

        return state.model_dump_json()

    @staticmethod
    def _checksum(state_json: str) -> str:
        """Calculate SHA-256 checkpoint digest."""
        return hashlib.sha256(
            state_json.encode("utf-8")
        ).hexdigest()

    def save(self, run_id: str, state: State) -> int:
        """Save a new immutable checkpoint."""
        self._validate_run_id(run_id)

        state_json = self._serialize(state)
        checksum = self._checksum(state_json)

        with self._lock:
            checkpoints = self._runs.setdefault(run_id, [])
            index = len(checkpoints)

            checkpoint = Checkpoint(
                run_id=run_id,
                index=index,
                state_json=state_json,
                created_at=time.time(),
                checksum=checksum,
            )

            checkpoints.append(checkpoint)

            return index

    def load(self, run_id: str, index: int = -1) -> State:
        """Load a checkpoint by index."""
        self._validate_run_id(run_id)
        self._validate_index(index)

        with self._lock:
            checkpoints = self._runs.get(run_id)

            if not checkpoints:
                raise RunNotFoundError(
                    f"No checkpoints found for run '{run_id}'."
                )

            resolved_index = (
                len(checkpoints) - 1 if index == -1 else index
            )

            if not 0 <= resolved_index < len(checkpoints):
                raise CheckpointNotFoundError(
                    f"Checkpoint index {resolved_index} does not "
                    f"exist for run '{run_id}'."
                )

            checkpoint = checkpoints[resolved_index]

        return checkpoint.restore()

    def list_checkpoints(self, run_id: str) -> list[Checkpoint]:
        """Return checkpoint metadata in chronological order."""
        self._validate_run_id(run_id)

        with self._lock:
            checkpoints = self._runs.get(run_id)

            if checkpoints is None:
                raise RunNotFoundError(
                    f"No checkpoints found for run '{run_id}'."
                )

            return list(checkpoints)

    def delete_run(self, run_id: str) -> None:
        """Delete all checkpoints belonging to a run."""
        self._validate_run_id(run_id)

        with self._lock:
            if run_id not in self._runs:
                raise RunNotFoundError(
                    f"No checkpoints found for run '{run_id}'."
                )

            del self._runs[run_id]

    def fork(
        self,
        source_run_id: str,
        checkpoint_index: int = -1,
        new_run_id: str | None = None,
    ) -> str:
        """Atomically create a new run from an existing checkpoint."""
        self._validate_run_id(source_run_id)
        self._validate_index(checkpoint_index)

        forked_run_id = new_run_id or str(uuid4())
        self._validate_run_id(forked_run_id)

        if forked_run_id == source_run_id:
            raise ValueError("Cannot fork a run into itself.")

        with self._lock:
            source_checkpoints = self._runs.get(source_run_id)

            if not source_checkpoints:
                raise RunNotFoundError(
                    f"No checkpoints found for run '{source_run_id}'."
                )

            if forked_run_id in self._runs:
                raise RunAlreadyExistsError(
                    f"Run '{forked_run_id}' already exists."
                )

            resolved_index = (
                len(source_checkpoints) - 1
                if checkpoint_index == -1
                else checkpoint_index
            )

            if not 0 <= resolved_index < len(source_checkpoints):
                raise CheckpointNotFoundError(
                    f"Checkpoint index {resolved_index} does not "
                    f"exist for run '{source_run_id}'."
                )

            source_checkpoint = source_checkpoints[resolved_index]

            # Verify before creating the fork.
            state = source_checkpoint.restore()

            state_json = self._serialize(state)

            checkpoint = Checkpoint(
                run_id=forked_run_id,
                index=0,
                state_json=state_json,
                created_at=time.time(),
                checksum=self._checksum(state_json),
                parent_run_id=source_run_id,
                parent_checkpoint_index=resolved_index,
            )

            self._runs[forked_run_id] = [checkpoint]

            return forked_run_id
