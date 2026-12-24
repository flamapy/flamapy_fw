"""A plugin may bring only operations or transformations, and must not get in the way of others."""
import types
from typing import Any

import pytest

from flamapy.core.exceptions import PluginNotFound
from flamapy.core.models import VariabilityModel
from flamapy.core.plugins import Plugin, Plugins


class SomeModel(VariabilityModel):
    @staticmethod
    def get_extension() -> str:
        return 'some'


class ChildModel(SomeModel):
    pass


def _plugins() -> tuple[Plugins, Plugin]:
    without, own = Plugin(types.ModuleType('without_model')), Plugin(types.ModuleType('own_model'))
    model: Any = SomeModel
    own.variability_model = model
    return Plugins([without, own]), own


def test_the_plugins_after_it_are_found() -> None:
    plugins, own = _plugins()
    assert plugins.get_plugin_by_extension('some') is own
    assert plugins.get_plugin_by_variability_model(SomeModel()) is own
    assert plugins.get_plugin_by_variability_model(ChildModel()) is own


def test_what_nobody_handles_is_still_not_found() -> None:
    plugins, _ = _plugins()
    with pytest.raises(PluginNotFound):
        plugins.get_plugin_by_extension('other')
