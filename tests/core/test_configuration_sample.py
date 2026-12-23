"""Lists of configurations, and their CSV files."""
import pytest

from flamapy.core.discover import DiscoverMetamodels
from flamapy.core.exceptions import ConfigurationNotFound, FlamaException, ParsingException
from flamapy.metamodels.configuration_metamodel.models import Configuration
from flamapy.metamodels.configuration_sample_metamodel.models import ConfigurationSample
from flamapy.metamodels.configuration_sample_metamodel.transformations import (
    ConfigurationSampleCSVReader,
    ConfigurationSampleCSVWriter,
)


def _read(tmp_path, text: str) -> ConfigurationSample:
    path = tmp_path / 'sample.csv'
    path.write_text(text, encoding='utf-8')
    return ConfigurationSampleCSVReader(str(path)).transform()


def test_a_sample_is_a_list_of_configurations():
    sample = ConfigurationSample([Configuration({'A': True}), {'B': False, 'A': True}])
    assert len(sample) == 2
    assert sample[1] == Configuration({'B': False, 'A': True})
    assert [configuration.get_selected_elements() for configuration in sample] == [['A'], ['A']]
    assert sample.get_elements() == ['A', 'B']


def test_the_format(tmp_path):
    sample = ConfigurationSample([{'A': True, 'B': False}, {'A': True, 'N': 3}])
    path = tmp_path / 'sample.csv'
    text = ConfigurationSampleCSVWriter(str(path), sample).transform()
    assert text.splitlines() == ['A,B,N', 'True,False,', 'True,,3']
    assert path.read_bytes().decode() == text
    assert ConfigurationSampleCSVWriter(None, sample).transform() == text


def test_columns_and_complete_products():
    sample = ConfigurationSample([{'A': True}, {'B': True}])
    text = ConfigurationSampleCSVWriter(
        None, sample, elements=['C', 'B', 'A'], complete=True).transform()
    assert text.splitlines() == ['C,B,A', 'False,False,True', 'False,True,False']
    with pytest.raises(FlamaException, match='not in the columns: B'):
        ConfigurationSampleCSVWriter(None, sample, elements=['A']).transform()


@pytest.mark.parametrize('value', [
    True, False, None, 3, -2, 1.5, '', ' ', 'text', 'with, comma', 'with "quotes"', "it's", '3',
    'true', 'None', ' spaces ', 'two\nlines', '\u00f1', [1, 'a'], {'a': 1}, '[1]', '1_0'])
def test_values_are_the_same_when_read_again(tmp_path, value):
    sample = ConfigurationSample([{'A': value}, {'B': True}, {'A': True, 'B': value}, {}])
    path = str(tmp_path / 'sample.csv')
    ConfigurationSampleCSVWriter(path, sample).transform()
    read = ConfigurationSampleCSVReader(path).transform()
    assert read == sample
    assert [type(c.elements.get('A')) for c in read] == [type(c.elements.get('A')) for c in sample]


def test_names_are_the_same_when_read_again(tmp_path):
    names = ['a b', ' space', 'x,y', 'q"q', '\u00f1', 'A.B']
    sample = ConfigurationSample([dict.fromkeys(names, True)])
    path = str(tmp_path / 'sample.csv')
    ConfigurationSampleCSVWriter(path, sample).transform()
    assert ConfigurationSampleCSVReader(path).transform().get_elements() == names


def test_reads_spaces_blank_lines_and_the_mark_of_spreadsheets(tmp_path):
    sample = _read(tmp_path, '\ufeffA, B\n\nTRUE, false\n\n true ,\n')
    assert sample == ConfigurationSample([{'A': True, 'B': False}, {'A': True}])


def test_no_configurations(tmp_path):
    assert len(_read(tmp_path, 'A,B\n')) == 0


@pytest.mark.parametrize('text, message', [
    ('', 'first row must have the names'), ('A,B,A\nTrue,True,True\n', 'repeats: A'),
    ('A,,B\n', 'Column 2 has no name'), ('A,B\nTrue,True\nTrue\n', 'Line 3: expected 2 values'),
    ('A\nTrue,True\n', 'Line 2: expected 1 values but found 2')])
def test_errors_say_where(tmp_path, text, message):
    with pytest.raises(ParsingException, match=message):
        _read(tmp_path, text)


def test_a_missing_file(tmp_path):
    with pytest.raises(ConfigurationNotFound):
        ConfigurationSampleCSVReader(str(tmp_path / 'no.csv')).transform()


def test_the_framework_reads_and_writes_samples(tmp_path):
    search = DiscoverMetamodels()
    path = str(tmp_path / 'sample.csv')
    sample = ConfigurationSample([{'A': True}, {'A': False}])
    search.use_transformation_m2t(sample, path)
    assert search.use_transformation_t2m(path, 'configuration_sample') == sample
