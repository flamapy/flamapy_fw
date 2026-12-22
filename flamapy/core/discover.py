import inspect
import logging
from importlib import import_module
from importlib.metadata import EntryPoint, entry_points as metadata_entry_points
from pkgutil import iter_modules
from types import ModuleType
from typing import Any, Iterable, Optional, Protocol, Type, runtime_checkable, cast

from flamapy.core.exceptions import OperationNotFound
from flamapy.core.exceptions import ConfigurationNotFound
from flamapy.core.models import VariabilityModel
from flamapy.core.operations import Operation
from flamapy.core.operations.descriptor import OperationDescriptor, collect_descriptors
from flamapy.core.planner import shortest_chains
from flamapy.core.plugins import Operations, Plugin, Plugins, read_file
from flamapy.core.transformations import Transformation
from flamapy.core.transformations.text_to_model import TextToModel
from flamapy.core.transformations.model_to_model import ModelToModel
from flamapy.metamodels.configuration_metamodel.models.configuration import Configuration


LOGGER = logging.getLogger("discover")

# Plugins declare themselves via an entry point in this group whose value is the metamodel
# package (e.g. ``pysat = "flamapy.metamodels.pysat_metamodel"``). Entry points are the only
# discovery mechanism since 3.0 (the 2.x namespace-scan fallback is gone).
ENTRY_POINT_GROUP = "flamapy.plugins"


@runtime_checkable
class OperationWithConfiguration(Protocol):
    def set_configuration(self, configuration: Configuration) -> None:
        pass


class DiscoverMetamodels:
    """Discovers installed plugins through ``flamapy.plugins`` entry points.

    Since 3.0 an entry point is the only way a plugin registers (the 2.x namespace scan
    over ``flamapy.metamodels`` is gone). Passing ``entry_points`` explicitly takes full
    control of discovery, which is how tests inject synthetic plugins.
    """

    _instance: Optional["DiscoverMetamodels"] = None

    def __init__(self, entry_points: Optional[Iterable[EntryPoint]] = None) -> None:
        self._injected_entry_points = (
            list(entry_points) if entry_points is not None else None
        )
        self.plugins: Plugins = self.discover()

    @classmethod
    def instance(cls) -> "DiscoverMetamodels":
        """A process-wide shared instance, avoiding redundant discovery scans."""
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    def search_classes(self, module: ModuleType) -> list[Any]:
        classes = []
        for _, file_name, ispkg in iter_modules(module.__path__, module.__name__ + "."):
            if ispkg:
                classes += self.search_classes(import_module(file_name))
            else:
                _file = import_module(file_name)
                classes += [
                    member
                    for member in inspect.getmembers(_file, inspect.isclass)
                    if member[1].__module__ == _file.__name__
                ]

        return classes

    def _build_plugin(
        self, module: ModuleType, entry_point_name: Optional[str] = None
    ) -> Plugin:
        plugin = Plugin(module=module, entry_point_name=entry_point_name)
        for _, _class in self.search_classes(module):
            if not _class.__module__.startswith(module.__package__):
                continue  # Exclude modules not in current package
            inherit = _class.mro()

            if Operation in inherit:
                plugin.append_operation(_class)
            elif Transformation in inherit:
                plugin.append_transformations(_class)
            elif VariabilityModel in inherit:
                plugin.variability_model = _class
        return plugin

    def discover(self) -> Plugins:
        plugins = Plugins()
        covered_modules: set[str] = set()

        if self._injected_entry_points is not None:
            found_entry_points: list[EntryPoint] = self._injected_entry_points
        else:
            found_entry_points = list(metadata_entry_points(group=ENTRY_POINT_GROUP))

        for entry_point in found_entry_points:
            try:
                module = entry_point.load()
            except Exception:  # pylint: disable=broad-except
                # The distribution is installed but its package is not importable in this
                # environment (e.g. a shadowed namespace during another package's test run).
                LOGGER.exception(
                    "Could not load plugin entry point %s=%s", entry_point.name,
                    entry_point.value)
                continue
            if module.__name__ in covered_modules:
                continue
            covered_modules.add(module.__name__)
            plugins.append(self._build_plugin(module, entry_point_name=entry_point.name))
        return plugins

    def reload(self) -> None:
        self.plugins = self.discover()

    def get_operations(self) -> list[Type[Operation]]:
        """Get the operations for all modules"""
        operations: list[Type[Operation]] = []
        for plugin in self.plugins:
            operations += plugin.operations
        return operations

    def get_name_operations(self) -> list[str]:
        operations = []
        for operation in self.get_operations():
            operations.append(operation.__name__)
            base = operation.__base__.__name__ if operation.__base__ else ""
            if base != "ABC":
                operations.append(base)

        return operations

    def available_operations(self) -> dict[str, OperationDescriptor]:
        """Facade descriptors of every discovered operation that declares one, keyed by public name.

        This is the single source the facade, CLI and REST derive their operation surface from.
        """
        return collect_descriptors(self.get_operations())

    def get_transformations(self) -> list[Type[Transformation]]:
        """Get transformations for all modules"""
        transformations: list[Type[Transformation]] = []
        for plugin in self.plugins:
            transformations += plugin.transformations
        return transformations

    def get_transformations_t2m(self) -> list[Type[TextToModel]]:
        """Get t2m transformations for all modules"""

        transformations: list[Type[TextToModel]] = []
        for plugin in self.plugins:
            transformations += [t for t in plugin.transformations if issubclass(t, TextToModel)]
        return transformations

    def get_transformations_m2m(self) -> list[Type[ModelToModel]]:
        """Get m2m transformations for all modules"""

        transformations: list[Type[ModelToModel]] = []
        for plugin in self.plugins:
            transformations += [t for t in plugin.transformations if issubclass(t, ModelToModel)]
        return transformations

    def get_operations_by_plugin(self, plugin_name: str) -> Operations:
        return self.plugins.get_operations_by_plugin_name(plugin_name)

    def get_plugins_with_operation(self, operation_name: str) -> list[Plugin]:
        return [
            plugin
            for plugin in self.plugins
            if operation_name in self.get_name_operations_by_plugin(plugin.name)
        ]

    def get_name_operations_by_plugin(self, plugin_name: str) -> list[str]:
        operations = []
        for operation in self.get_operations_by_plugin(plugin_name):
            operations.append(operation.__name__)
            base = operation.__base__.__name__ if operation.__base__ else ""
            if base != "ABC":
                operations.append(base)

        return operations

    def get_variability_models(self) -> list[VariabilityModel]:
        return self.plugins.get_variability_models()

    def get_plugins(self) -> list[str]:
        return self.plugins.get_plugin_names()

    def use_transformation_m2t(self, src: VariabilityModel, dst: str) -> str:
        plugin = self.plugins.get_plugin_by_variability_model(src)
        return plugin.use_transformation_m2t(src, dst)

    def use_transformation_t2m(self, src: str, dst: str, **options: Any) -> VariabilityModel:
        """Read ``src`` with a reader of the ``dst`` plugin. ``options`` are passed to the
        reader when it declares them, e.g. ``allow_malformed_model=True``."""
        plugin = self.plugins.get_plugin_by_extension(dst)
        return plugin.use_transformation_t2m(src, **options)

    def use_transformation_m2m(self, src: VariabilityModel, dst: str) -> VariabilityModel:
        plugin = self.plugins.get_plugin_by_extension(dst)
        return plugin.use_transformation_m2m(src, dst)

    def get_operation(self, src: VariabilityModel, operation_name: str) -> Operation:
        plugin = self.plugins.get_plugin_by_variability_model(src)
        return plugin.get_operation(operation_name)

    def use_operation(self, src: VariabilityModel, operation_name: str) -> Operation:
        plugin = self.plugins.get_plugin_by_variability_model(src)
        operation = plugin.get_operation(operation_name)
        return plugin.use_operation(operation, src)

    # pylint: disable=too-many-arguments
    def use_operation_from_vm(
        self,
        operation_name: str,
        vm_orig: VariabilityModel,
        plugin_name: Optional[str] = None,
        configuration_file: Optional[str] = None,
        is_full: Optional[bool] = False,
    ) -> Any:
        if operation_name not in self.get_name_operations():
            raise OperationNotFound(f"No installed plugin has the operation '{operation_name}'.")
        vm_temp = vm_orig
        if plugin_name is not None:
            plugin = self.plugins.get_plugin_by_name(plugin_name)
            # vm_temp = plugin.use_transformation_t2m(file)
        else:
            # vm_temp = self.__transform_to_model_from_file(file)
            plugin = self.plugins.get_plugin_by_extension(vm_orig.get_extension())

            if operation_name not in self.get_name_operations_by_plugin(plugin.name):
                plugin, vm_temp = self._route_to_operation(plugin, vm_temp, operation_name)

        operation = plugin.get_operation(operation_name)
        if isinstance(operation, OperationWithConfiguration):
            if configuration_file is None:
                raise ConfigurationNotFound(
                    f"The operation '{operation_name}' needs a configuration_file.")
            configuration = self.__transform_to_model_from_file(
                configuration_file, configuration=True)
            configuration = cast(Configuration, configuration)
            is_full_value = is_full if is_full is not None else False
            configuration.set_full(is_full_value)
            operation.set_configuration(configuration)

        operation = plugin.use_operation(operation, vm_temp)

        return operation.get_result()

    # pylint: disable=too-many-arguments
    def use_operation_from_file(
        self,
        operation_name: str,
        file: str,
        plugin_name: Optional[str] = None,
        configuration_file: Optional[str] = None,
        is_full: Optional[bool] = False,
    ) -> Any:
        if operation_name not in self.get_name_operations():
            raise OperationNotFound(f"No installed plugin has the operation '{operation_name}'.")

        if plugin_name is not None:
            plugin = self.plugins.get_plugin_by_name(plugin_name)
            vm_temp = plugin.use_transformation_t2m(file)
        else:
            vm_temp = self.__transform_to_model_from_file(file)
            plugin = self.plugins.get_plugin_by_extension(vm_temp.get_extension())

            if operation_name not in self.get_name_operations_by_plugin(plugin.name):
                plugin, vm_temp = self._route_to_operation(plugin, vm_temp, operation_name)

        operation = plugin.get_operation(operation_name)
        if isinstance(operation, OperationWithConfiguration):
            if configuration_file is None:
                raise ConfigurationNotFound(
                    f"The operation '{operation_name}' needs a configuration_file.")
            configuration = self.__transform_to_model_from_file(
                configuration_file, configuration=True)
            configuration = cast(Configuration, configuration)
            is_full_value = is_full if is_full is not None else False
            configuration.set_full(is_full_value)
            operation.set_configuration(configuration)

        operation = plugin.use_operation(operation, vm_temp)
        return operation.get_result()

    def __transform_to_model_from_file(
        self, file: str, *, configuration: bool = False
    ) -> VariabilityModel:
        """Read a model, or a configuration: both may be '.json' files."""
        readers = [reader for plugin in self.plugins for reader in plugin.transformations
                   if issubclass(reader, TextToModel)
                   and (plugin.variability_model is Configuration) == configuration]
        return read_file(file, readers)

    def _route_to_operation(
        self, plugin: Plugin, model: VariabilityModel, operation_name: str
    ) -> tuple[Plugin, VariabilityModel]:
        """Route ``model`` to a plugin implementing ``operation_name`` (planner BFS).

        Replaces the 2.x-era recursive extension-graph search: the shortest
        model-to-model chain wins, deterministic name tie-break.
        """
        edges = [(m2m.get_source_extension(), m2m.get_destination_extension())
                 for m2m in self.get_transformations_m2m()]
        chains = shortest_chains(plugin.get_extension(), edges)
        best: Optional[tuple[tuple[int, str], Plugin, tuple[tuple[str, str], ...]]] = None
        for candidate in self.get_plugins_with_operation(operation_name):
            try:
                extension = candidate.get_extension()
            except AttributeError:
                continue  # operation-only plugin without a model of its own
            if extension not in chains:
                continue
            key = (len(chains[extension]), candidate.name)
            if best is None or key < best[0]:
                best = (key, candidate, chains[extension])
        if best is None:
            raise NotImplementedError("Way to execute operation not found")
        _, target_plugin, chain = best
        for _, destination in chain:
            model = self.plugins.get_plugin_by_extension(
                destination).use_transformation_m2m(model, destination)
        return target_plugin, model
