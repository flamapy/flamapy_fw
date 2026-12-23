import csv
import io
from typing import Any, Optional, cast

from flamapy.core.exceptions import FlamaException
from flamapy.core.models import VariabilityModel
from flamapy.core.transformations import ModelToText
from flamapy.metamodels.configuration_metamodel.models import Configuration
from flamapy.metamodels.configuration_metamodel.transformations.configuration_basic_reader import (
    convert,
)
from flamapy.metamodels.configuration_sample_metamodel.models import ConfigurationSample


class ConfigurationSampleCSVWriter(ModelToText):
    """Writes a list of configurations to a CSV file, in the format that
    ConfigurationSampleCSVReader reads.

    ``elements`` are the columns, in order; by default, the elements of the configurations.
    A configuration that does not have an element leaves its cell empty: it is undecided. With
    ``complete=True`` the configurations are complete products, and the cell is False.
    """

    @staticmethod
    def get_destination_extension() -> str:
        return 'csv'

    def __init__(self, path: Optional[str], source_model: VariabilityModel, *,
                 elements: Optional[list[Any]] = None, complete: bool = False) -> None:
        self._path = path
        self._sample = cast(ConfigurationSample, source_model)
        self._elements = elements
        self._complete = complete

    def transform(self) -> str:
        used = self._sample.get_elements()
        elements = used if self._elements is None else self._elements
        left_out = set(used).difference(elements)
        if left_out:
            raise FlamaException('The configurations have elements that are not in the columns: '
                                 f"{', '.join(sorted(map(str, left_out)))}")
        output = io.StringIO()
        names = [str(element) for element in elements]
        # The reader takes the spaces before a name for separation, unless it is quoted.
        quoted = any(name != name.strip() for name in names)
        csv.writer(output, quoting=csv.QUOTE_ALL if quoted else csv.QUOTE_MINIMAL).writerow(names)
        csv.writer(output).writerows(
            [self._cell(configuration, element) for element in elements]
            for configuration in self._sample)
        text = output.getvalue()
        if self._path is not None:
            with open(self._path, 'w', newline='', encoding='utf-8') as file:
                file.write(text)
        return text

    def _cell(self, configuration: Configuration, element: Any) -> str:
        if element not in configuration.elements:
            return 'False' if self._complete else ''
        value = configuration.elements[element]
        text = str(value)
        # A text that would be read as something else, such as '3' or 'true', keeps its quotes.
        if isinstance(value, str) and (text != text.strip() or convert(text) != text):
            return repr(value)
        return text
