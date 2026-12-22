"""Traffic split requests that cannot be done. Each message is shown to the user as it is."""


class TrafficError(Exception):
    pass


class SameVersion(TrafficError):
    def __init__(self) -> None:
        super().__init__("the two versions must be different")


class NotReady(TrafficError):
    def __init__(self, ref: str, state: str | None) -> None:
        what = "is not deployed" if state is None else f"is not ready (state: {state})"
        super().__init__(f"{ref} {what}; deploy it and wait until it is ready")
