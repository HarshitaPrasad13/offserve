"""Rollout requests that cannot be done. Each message is shown to the user as it is."""


class RolloutError(Exception):
    pass


class AlreadyInProgress(RolloutError):
    def __init__(self, name: str, state: str) -> None:
        super().__init__(f"a rollout of {name} is already in progress (state: {state})")


class NoReadyVersion(RolloutError):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} has no ready version to roll out from; deploy one first")


class MoreThanOneReady(RolloutError):
    def __init__(self, name: str, versions: list[str]) -> None:
        super().__init__(
            f"{name} has more than one ready version ({', '.join(versions)}); "
            "undeploy all but one first"
        )


class AlreadyServing(RolloutError):
    def __init__(self, name: str, version: str) -> None:
        super().__init__(f"{name}:{version} is already the version serving {name}")


class NoBaseline(RolloutError):
    """The old version has no score to compare with (step 5 rule 5)."""

    def __init__(self, ref: str, dataset: str, version: int) -> None:
        super().__init__(
            f"{ref} has no eval score on {dataset} v{version}; run platform eval run {ref} first"
        )


class NothingToRollBack(RolloutError):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} has no rollout to roll back")


class Finishing(RolloutError):
    def __init__(self, name: str) -> None:
        super().__init__(f"the rollout of {name} is finishing; roll back when it is complete")


class InProgress(RolloutError):
    """Traffic changes and undeploys of a rollout's versions belong to the rollout (rule 13)."""

    def __init__(self, name: str) -> None:
        super().__init__(f"a rollout of {name} is in progress; use platform rollback {name}")
