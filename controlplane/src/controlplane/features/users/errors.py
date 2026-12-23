"""User requests that cannot be done. Each message is shown to the user as it is."""


class UserError(Exception):
    pass


class AlreadyInitialised(UserError):
    def __init__(self) -> None:
        super().__init__("an admin already exists; use platform login")


class UserExists(UserError):
    def __init__(self, username: str) -> None:
        super().__init__(f"user '{username}' already exists")


class UserNotFound(UserError):
    def __init__(self, username: str) -> None:
        super().__init__(f"user '{username}' does not exist")


class TeamNotFound(UserError):
    def __init__(self, team: str) -> None:
        super().__init__(f"team '{team}' does not exist")


class LastAdmin(UserError):
    def __init__(self, username: str) -> None:
        super().__init__(f"'{username}' is the last active admin and cannot be disabled")


class NotAnActiveAdmin(UserError):
    def __init__(self, username: str) -> None:
        super().__init__(f"'{username}' is not an active admin")


class WrongLogin(UserError):
    """The same for a wrong password, an unknown user and a disabled user, on purpose."""

    def __init__(self) -> None:
        super().__init__("wrong username or password")


class TooManyFailures(UserError):
    def __init__(self, retry_after: int) -> None:
        super().__init__(f"too many failed logins for this username; try again in {retry_after} s")
        self.retry_after = retry_after
