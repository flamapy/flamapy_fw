from abc import ABC, abstractmethod
from typing import Optional

from flamapy.core.models.language_level import LanguageLevel


class VariabilityModel(ABC):
    @staticmethod
    @abstractmethod
    def get_extension() -> str:
        """Plugin file extension"""

    def canonical_hash(self) -> Optional[str]:
        """A stable content hash of the model, for provenance and caching.

        Model classes with a canonical serialization override this (FeatureModel hashes
        its canonical UVL form); the default None means "no canonical form available".
        """
        return None

    def language_level(self) -> Optional[LanguageLevel]:
        """What a backend must support to analyse the whole model, for the query planner.

        The default None means "unknown": the planner cannot choose a backend for the model.
        """
        return None

    def size(self) -> Optional[int]:
        """The number of features, for the planner's estimates; None when it is unknown."""
        return None

    def resolve_imports(self) -> 'VariabilityModel':
        """This model with the models it imports, if any, as part of it: what the operations
        analyse. The default is the model itself."""
        return self


class VariabilityElement:
    def __init__(self, name: str) -> None:
        self.name = name
