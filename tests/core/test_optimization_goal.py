import pytest

from flamapy.core.exceptions import FlamaException
from flamapy.core.operations.attribute_optimization import (
    AttributeOptimization, OptimizationGoal)


class _Recorder:
    def set_attributes(self, attributes):
        self.attributes = attributes


def _goals(objectives):
    recorder = _Recorder()
    AttributeOptimization.facade.input_adapter(recorder, None, {'objectives': objectives})
    return recorder.attributes


@pytest.mark.parametrize('goal', [OptimizationGoal.MINIMIZE, 'Minimize', 'minimize', ' MIN '])
def test_minimize_is_understood(goal):
    assert _goals({'price': goal}) == {'price': OptimizationGoal.MINIMIZE}


@pytest.mark.parametrize('goal', [OptimizationGoal.MAXIMIZE, 'Maximize', 'max'])
def test_maximize_is_understood(goal):
    assert _goals({'price': goal}) == {'price': OptimizationGoal.MAXIMIZE}


@pytest.mark.parametrize('goal', ['nonsense', 'minimum cost', None, 1])
def test_an_unknown_goal_is_an_error(goal):
    with pytest.raises(FlamaException, match='Unknown optimization goal'):
        _goals({'price': goal})


def test_a_single_name_is_minimized():
    assert _goals('price') == {'price': OptimizationGoal.MINIMIZE}
