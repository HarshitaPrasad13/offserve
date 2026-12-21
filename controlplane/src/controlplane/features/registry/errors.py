from controlplane.core.names import model_ref


class RegistryError(Exception):
    """A registry request that cannot be done. The message is shown to the user as it is."""


class VersionNotRegistered(RegistryError):
    def __init__(self, name: str, version: str) -> None:
        super().__init__(f"{model_ref(name, version)} is not registered")


class VersionAlreadyRegistered(RegistryError):
    def __init__(self, name: str, version: str) -> None:
        super().__init__(f"{model_ref(name, version)} is already registered")


class LicenseRequired(RegistryError):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} is a new model: give its license with --license")


class LicenseMismatch(RegistryError):
    def __init__(self, name: str, stored: str, given: str) -> None:
        super().__init__(f"{name} is registered with license {stored}, not {given}")


class VersionInUse(RegistryError):
    """Refused because the version is deployed (rule 20)."""

    def __init__(self, name: str, version: str, state: str) -> None:
        ref = model_ref(name, version)
        super().__init__(f"{ref} is deployed (state: {state}); run platform undeploy {ref} first")
