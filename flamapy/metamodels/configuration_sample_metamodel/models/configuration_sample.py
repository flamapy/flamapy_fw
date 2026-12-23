from typing import Any, Iterable, Iterator, Mapping

from flamapy.core.models import VariabilityModel
from flamapy.metamodels.configuration_metamodel.models import Configuration


class ConfigurationSample(VariabilityModel):
    """A list of configurations, in order and with repetitions.

    It takes the result of any sampling or enumeration operation: configurations, or
    dictionaries of elements and values.
    """

    @staticmethod
    def get_extension() -> str:
        return 'configuration_sample'

    def __init__(self, configurations: Iterable[Configuration | Mapping[Any, Any]] = ()) -> None:
        self.configurations: list[Configuration] = [
            configuration if isinstance(configuration, Configuration)
            else Configuration(dict(configuration)) for configuration in configurations]

    def get_elements(self) -> list[Any]:
        """The elements of all the configurations, without repetitions."""
        return list(dict.fromkeys(
            element for configuration in self.configurations for element in configuration))

    def __iter__(self) -> Iterator[Configuration]:
        return iter(self.configurations)

    def __len__(self) -> int:
        return len(self.configurations)

    def __getitem__(self, index: int) -> Configuration:
        return self.configurations[index]

    def __eq__(self, other: object) -> bool:
        return (isinstance(other, ConfigurationSample)
                and self.configurations == other.configurations)

    __hash__ = None  # type: ignore[assignment]  # it can change

    def __repr__(self) -> str:
        return f'ConfigurationSample({self.configurations})'
