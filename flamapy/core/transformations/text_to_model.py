from abc import abstractmethod

from flamapy.core.models import VariabilityModel
from flamapy.core.transformations import Transformation


class TextToModel(Transformation):
    @staticmethod
    @abstractmethod
    def get_source_extension() -> str:
        pass

    @abstractmethod
    def __init__(self, path: str) -> None:
        """Prepare to read the file at `path`.

        `path` is the whole path of the file, absolute or relative to the current directory,
        and with its extension: no extension is added. A reader does not check the extension;
        `DiscoverMetamodels` uses it to choose the reader."""

    @abstractmethod
    def transform(self) -> VariabilityModel:
        pass
