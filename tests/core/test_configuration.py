"""The decisions of a configuration as the literals of a solver."""
import pytest

from flamapy.core.exceptions import FlamaException
from flamapy.metamodels.configuration_metamodel.models import Configuration

VARIABLES = {'A': 1, 'B': 2, 'C': 3}


def test_literals():
    configuration = Configuration({'A': True, 'C': False})
    assert configuration.literals(VARIABLES) == [1, -3]
    configuration.set_full(True)
    assert sorted(configuration.literals(VARIABLES)) == [-3, -2, 1]
    assert Configuration({}).literals(VARIABLES) == []


def test_literals_of_an_unknown_element():
    with pytest.raises(FlamaException, match='not in the model: Z'):
        Configuration({'Z': True}).literals(VARIABLES)
