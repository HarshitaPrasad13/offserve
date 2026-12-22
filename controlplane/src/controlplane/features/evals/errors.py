"""Eval requests that cannot be done. Each message is shown to the user as it is."""


class EvalError(Exception):
    pass


class DatasetNotFound(EvalError):
    def __init__(self, name: str, version: int | None) -> None:
        if version is None:
            super().__init__(f"dataset '{name}' has no versions")
        else:
            super().__init__(f"dataset '{name}' version {version} does not exist")


class DatasetInvalid(EvalError):
    def __init__(self, name: str, version: int, problem: str, line: int | None = None) -> None:
        where = f"dataset {name} v{version}"
        super().__init__(f"{where}, line {line}: {problem}" if line else f"{where} {problem}")


class DatasetChanged(EvalError):
    def __init__(self, name: str, version: int) -> None:
        super().__init__(
            f"dataset {name} v{version} has changed since it was first used; "
            "make a new version instead"
        )


class NotReady(EvalError):
    def __init__(self, ref: str, state: str | None) -> None:
        what = "is not deployed" if state is None else f"is not ready (state: {state})"
        super().__init__(f"{ref} {what}; deploy it and wait until it is ready")


class AlreadyRunning(EvalError):
    def __init__(self, ref: str, run_id: str) -> None:
        super().__init__(f"an eval of {ref} is already running (run {run_id})")


class RunNotFound(EvalError):
    def __init__(self, run_id: str) -> None:
        super().__init__(f"eval run {run_id} does not exist")


class NoRuns(EvalError):
    def __init__(self, ref: str) -> None:
        super().__init__(f"no eval runs for {ref}")
