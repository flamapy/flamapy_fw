"""Errors name what failed: 2.x raised several of them without a message."""
import pytest

from flamapy.core.exceptions import (
    ConfigurationNotFound, FlamaException, ParsingException, PluginNotFound,
    TransformationNotFound)
from flamapy.core.plugins import Plugins, read_file
from flamapy.core.transformations import TextToModel
from flamapy.metamodels.configuration_metamodel.models.configuration import Configuration
from flamapy.metamodels.configuration_metamodel.transformations import ConfigurationBasicReader


class _BrokenReader(TextToModel):
    @staticmethod
    def get_source_extension():
        return 'foo'

    def __init__(self, path):
        self.path = path

    def transform(self):
        return {}['features']


def test_a_raw_reader_error_becomes_a_parsing_exception_without_the_folder():
    with pytest.raises(ParsingException) as error:
        read_file('/secret/folder/model.foo', [_BrokenReader])
    assert str(error.value) == "'model.foo' is not a valid foo file (KeyError: 'features')"
    assert isinstance(error.value, FlamaException)


def test_an_unknown_extension_lists_the_known_ones():
    with pytest.raises(TransformationNotFound, match="No installed reader for 'm.bar'.*foo"):
        read_file('m.bar', [_BrokenReader])


def test_an_unknown_plugin_is_named():
    with pytest.raises(PluginNotFound, match="handles 'zz' models.*none"):
        Plugins().get_plugin_by_extension('zz')


def _read(tmp_path, text):
    path = tmp_path / 'c.csvconf'
    path.write_text(text)
    return ConfigurationBasicReader(str(path)).transform()


def test_a_configuration_line_without_a_value_is_located(tmp_path):
    with pytest.raises(ParsingException, match="c.csvconf, line 2: expected 'element,value'"):
        _read(tmp_path, 'A,True\nB\n')


def test_blank_configuration_lines_are_skipped(tmp_path):
    assert _read(tmp_path, 'A,True\n\nB,False\n').elements == {'A': True, 'B': False}


def test_a_missing_configuration_is_named():
    with pytest.raises(ConfigurationNotFound, match='nope.csvconf'):
        ConfigurationBasicReader('nope.csvconf').transform()


def test_unknown_configuration_elements_get_a_suggestion():
    with pytest.raises(FlamaException, match=r"Bluetoth \(did you mean 'Bluetooth'\?\), zz"):
        Configuration({'Bluetoth': True, 'zz': True, 'GPS': True}).check_elements(
            ['Bluetooth', 'GPS'])
    Configuration({'GPS': True}).check_elements(['GPS'])
