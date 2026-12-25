"""The one interface the control plane uses to run model servers.

The deployment manager only talks to `RuntimeDriver`. Docker implements it now; a Kubernetes
driver can implement the same methods later without the rest of the code changing.
"""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class Mount:
    source: str
    target: str
    read_only: bool = True


@dataclass(frozen=True)
class ContainerSpec:
    """Everything needed to start one model server, independent of where it runs."""

    name: str
    image: str
    command: tuple[str, ...]
    environment: dict[str, str] = field(default_factory=dict)
    mounts: tuple[Mount, ...] = ()
    network_alias: str = ""
    gpu: bool = False
    # Locked down (Phase 5 step 5, rule 20): run as this "uid:gid" instead of the image's user,
    # with a read-only root (only `tmpfs` folders writable, in memory), no way to gain
    # privileges, and these Linux capabilities dropped. The defaults leave the image as it is.
    user: str | None = None
    read_only: bool = False
    tmpfs: tuple[str, ...] = ()
    no_new_privileges: bool = False
    cap_drop: tuple[str, ...] = ()


@dataclass(frozen=True)
class ContainerStatus:
    running: bool
    exit_code: int | None


@dataclass(frozen=True)
class NetworkMove:
    """A model container that was also on other networks and now is on its own only."""

    container: str
    left: tuple[str, ...]
    network: str


class StartFailed(Exception):
    """The container could not be started. The message says why, for the user."""


class RuntimeDriver(Protocol):
    async def start(self, deployment_id: str, spec: ContainerSpec) -> None:
        """Start a container for the deployment. Raises StartFailed."""

    async def remove(self, deployment_id: str) -> None:
        """Stop and remove the deployment's container. Does nothing if there is none."""

    async def inspect(self, deployment_id: str) -> ContainerStatus | None:
        """The container's status, or None if the deployment has no container."""

    async def logs(self, deployment_id: str, tail: int) -> str | None:
        """The container's last `tail` log lines, or None if it has no container."""

    async def managed_deployment_ids(self) -> set[str]:
        """Deployment IDs of every container this platform started (found by label)."""

    async def isolate(self, deployment_id: str) -> NetworkMove | None:
        """Make sure the deployment's container is on the model network only, under the same
        name, without restarting it. Returns what was moved, or None if nothing was."""
