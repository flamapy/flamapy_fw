import pytest

from flamapy.core.exceptions import FlamaException, InputFileNotFound, InvalidInput
from flamapy.core.operations.descriptor import Input
from flamapy.core.plugins import read_file
from flamapy.core.transformations import TextToModel


@pytest.mark.parametrize('kind,wrong,right', [
    (str, 3, 'three'), (int, '3', 3), (int, True, 0), (int, 2.0, -1),
    (float, '1.5', 1), (bool, 1, False)])
def test_a_scalar_must_be_of_the_declared_type(kind, wrong, right):
    spec = Input('n', kind)
    spec.check(right)
    spec.check(None)  # optional
    with pytest.raises(InvalidInput, match="'n' must be"):
        spec.check(wrong)


def test_a_required_input_cannot_be_none():
    with pytest.raises(InvalidInput, match="'n' is required"):
        Input('n', int, required=True).check(None)


def test_a_configuration_is_a_path_or_a_mapping(tmp_path):
    spec = Input('configuration_path', str, kind='configuration')
    for value in ('a.csvconf', tmp_path, {'A': True}):
        spec.check(value)
    with pytest.raises(InvalidInput):
        spec.check(['A'])


class _Reader(TextToModel):
    @staticmethod
    def get_source_extension() -> str:
        return 'txt'

    @staticmethod
    def get_destination_extension() -> str:
        return 'model'

    def __init__(self, path: str) -> None:
        self.path = path

    def transform(self):
        with open(self.path, encoding='utf-8') as file:
            return file.read()


def test_a_missing_file_is_a_flama_exception_and_a_file_not_found_error(tmp_path):
    path = str(tmp_path / 'nope.txt')
    for expected in (FlamaException, InputFileNotFound, FileNotFoundError):
        with pytest.raises(expected, match="There is no file 'nope.txt'"):
            read_file(path, [_Reader])
    (tmp_path / 'folder.txt').mkdir()
    with pytest.raises(FlamaException, match="'folder.txt' cannot be read"):
        read_file(str(tmp_path / 'folder.txt'), [_Reader])
