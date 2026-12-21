class InspectionError(Exception):
    """Model files could not be used. The message is shown to the user as it is."""


class PathOutsideModelsDir(InspectionError):
    def __init__(self) -> None:
        super().__init__("path must be inside the models folder")


class NothingAtPath(InspectionError):
    def __init__(self, path: str) -> None:
        super().__init__(f"nothing found at {path} in the models folder")


class NotAModel(InspectionError):
    def __init__(self, path: str) -> None:
        super().__init__(
            f"{path} is not a model: expected a folder with config.json and .safetensors "
            "files, or a .gguf file"
        )


class MissingValue(InspectionError):
    def __init__(self, source: str, key: str) -> None:
        super().__init__(f"cannot read the model: {source} has no '{key}'")
