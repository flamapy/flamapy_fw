from abc import abstractmethod

from flamapy.core.models import VariabilityModel
from flamapy.core.transformations import Transformation


class ModelToText(Transformation):
    @staticmethod
    @abstractmethod
    def get_destination_extension() -> str:
        pass

    @abstractmethod
    def __init__(self, path: str, source_model: VariabilityModel) -> None:
        """Prepare to write `source_model` to `path`.

        `path` is the whole path of the file to write, absolute or relative to the current
        directory, and with its extension: it is used as it is, and no extension is added. An
        existing file is overwritten. Most writers also take None: they write no file, and
        `transform()` only returns the text."""

    @abstractmethod
    def transform(self) -> str:
        pass
