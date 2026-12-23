import csv

from flamapy.core.exceptions import ConfigurationNotFound, ParsingException
from flamapy.core.transformations import TextToModel
from flamapy.metamodels.configuration_metamodel.models import Configuration
from flamapy.metamodels.configuration_metamodel.transformations.configuration_basic_reader import (
    convert,
)
from flamapy.metamodels.configuration_sample_metamodel.models import ConfigurationSample


class ConfigurationSampleCSVReader(TextToModel):
    """Reads a list of configurations from a CSV file.

    The first row has the names of the elements (e.g., features), and each of the others is a
    configuration, with the value of each element:

        Pizza,Topping,Size
        True,False,3
        True,True,

    An element with an empty cell is undecided: the configuration does not have it.
    """

    @staticmethod
    def get_source_extension() -> str:
        return 'csv'

    def __init__(self, path: str) -> None:
        self._path: str = path

    def transform(self) -> ConfigurationSample:
        try:
            # utf-8-sig: spreadsheets may write a mark at the beginning of the file
            with open(self._path, newline='', encoding='utf-8-sig') as file:
                rows = csv.reader(file, skipinitialspace=True)
                elements = self._read_elements(next(rows, []))
                return ConfigurationSample([
                    self._read_configuration(elements, row, rows.line_num)
                    for row in rows if row])  # not the blank lines
        except FileNotFoundError as exc:
            raise ConfigurationNotFound(f'Configurations not found: {self._path}') from exc

    @staticmethod
    def _read_elements(row: list[str]) -> list[str]:
        if not row:
            raise ParsingException('The first row must have the names of the elements.')
        repeated = sorted({element for element in row if row.count(element) > 1})
        if repeated:
            raise ParsingException(f"The first row repeats: {', '.join(repeated)}")
        if '' in row:
            raise ParsingException(f'Column {row.index("") + 1} has no name in the first row.')
        return row

    @staticmethod
    def _read_configuration(elements: list[str], row: list[str], line: int) -> Configuration:
        if len(row) != len(elements):
            raise ParsingException(
                f'Line {line}: expected {len(elements)} values but found {len(row)}')
        return Configuration({element: convert(value)
                              for element, value in zip(elements, row) if value.strip()})
