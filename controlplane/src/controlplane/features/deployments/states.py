"""Deployment states and the only moves allowed between them (rule 36).

Every state change goes through `move`, so a forbidden change (like `failed` straight to
`ready`, rule 39) cannot happen anywhere by accident.
"""

from datetime import datetime
from enum import StrEnum
from typing import Protocol


class State(StrEnum):
    PENDING = "pending"
    LOADING = "loading"
    READY = "ready"
    # Undeployed while serving: gets no new requests, finishes the running ones, then stops.
    DRAINING = "draining"
    RESTARTING = "restarting"
    FAILED = "failed"
    STOPPING = "stopping"
    STOPPED = "stopped"


class Desired(StrEnum):
    RUNNING = "running"
    STOPPED = "stopped"


ALLOWED_MOVES: dict[State, frozenset[State]] = {
    # Started, or the start failed, or undeployed before it started.
    State.PENDING: frozenset({State.LOADING, State.RESTARTING, State.FAILED, State.STOPPING}),
    # Healthy, crashed, or its container was removed by hand (start it again: pending).
    State.LOADING: frozenset(
        {State.READY, State.RESTARTING, State.FAILED, State.STOPPING, State.PENDING}
    ),
    State.READY: frozenset(
        {State.RESTARTING, State.FAILED, State.DRAINING, State.STOPPING, State.PENDING}
    ),
    # Its running requests finished, its time ran out, or its container exited.
    State.DRAINING: frozenset({State.STOPPING}),
    # Restarted, or the restart itself failed (wait again, or give up).
    State.RESTARTING: frozenset({State.LOADING, State.RESTARTING, State.FAILED, State.STOPPING}),
    # Only a new deploy or an undeploy changes a failed deployment.
    State.FAILED: frozenset({State.PENDING, State.STOPPED}),
    State.STOPPING: frozenset({State.STOPPED}),
    State.STOPPED: frozenset({State.PENDING}),
}

# States in which a deployment holds (or is about to hold) memory for its model.
HOLDS_MEMORY = frozenset(
    {State.PENDING, State.LOADING, State.READY, State.RESTARTING, State.DRAINING, State.STOPPING}
)


class ForbiddenMove(Exception):
    def __init__(self, current: str, target: str) -> None:
        super().__init__(f"a deployment cannot go from {current} to {target}")


class HasState(Protocol):
    state: str
    state_changed_at: datetime


def move(deployment: HasState, target: State, now: datetime) -> None:
    current = State(deployment.state)
    if target not in ALLOWED_MOVES[current]:
        raise ForbiddenMove(current, target)
    deployment.state = target.value
    deployment.state_changed_at = now
