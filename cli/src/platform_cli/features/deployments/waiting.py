"""Waiting for a deployment to reach a state, showing each state it passes (rule 31)."""

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

POLL_SECONDS = 1.0

# Swapped by tests, so waiting takes no real time.
sleep: Callable[[float], None] = time.sleep
monotonic: Callable[[], float] = time.monotonic


@dataclass(frozen=True)
class WaitResult:
    deployment: dict[str, Any]
    timed_out: bool


def wait_for_state(
    fetch: Callable[[], dict[str, Any]],
    targets: set[str],
    timeout_seconds: float,
    on_change: Callable[[str], None],
) -> WaitResult:
    """Poll `fetch` until the state is one of `targets` or time runs out.

    `on_change` is called once for every new state, so the user sees each step.
    """
    deadline = monotonic() + timeout_seconds
    last_state = None
    while True:
        deployment = fetch()
        if deployment["state"] != last_state:
            last_state = deployment["state"]
            on_change(last_state)
        if last_state in targets:
            return WaitResult(deployment, timed_out=False)
        if monotonic() >= deadline:
            return WaitResult(deployment, timed_out=True)
        sleep(POLL_SECONDS)
