import inspect
import logging
from collections.abc import Collection
from importlib import import_module
from importlib.metadata import EntryPoint, entry_points as metadata_entry_points
from pkgutil import iter_modules
from types import ModuleType
from typing import Any, Iterable, Mapping, Optional, Protocol, Type, runtime_checkable, cast

from flamapy.core.exceptions import (
    ConfigurationNotFound,
    NoCompatibleBackendError,
    OperationNotFound,
    PluginNotFound,
)
from flamapy.core.models import VariabilityModel
from flamapy.core.models.language_level import LanguageLevel, MajorLevel
from flamapy.core.operations import Operation
from flamapy.core.operations.descriptor import OperationDescriptor, collect_descriptors
from flamapy.core.planner import Plan, plan, shortest_chains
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
        return self._get_operation(
            self.plugins.get_plugin_by_variability_model(src), operation_name)

    def _get_operation(self, plugin: Plugin, operation_name: str) -> Operation:
        """The operation of the plugin; when it has none, the error names the ones that do."""
        try:
            return plugin.get_operation(operation_name)
        except OperationNotFound as exc:
            others = ', '.join(sorted(
                other.name for other in self.get_plugins_with_operation(operation_name)))
            if not others:
                raise OperationNotFound(
                    f"No installed plugin has the operation '{operation_name}'.") from exc
            raise OperationNotFound(
                f"The '{plugin.name}' plugin does not have the operation '{operation_name}'. "
                f"These ones do: {others}.") from exc

    def use_operation(self, src: VariabilityModel, operation_name: str) -> Operation:
        plugin = self.plugins.get_plugin_by_variability_model(src)
        operation = self._get_operation(plugin, operation_name)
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
        """Run an operation on a model, transforming it first when it is needed.

        ``operation_name`` is the name of an implementation (``'PySATCoreFeatures'``), which is
        the one that runs, or the generic name of an operation with several of them
        (``'CoreFeatures'``). The query planner then chooses, as in the Python facade: only
        among the exact implementations that support the whole model, and it raises
        :class:`NoCompatibleBackendError` when there is none. ``plugin_name`` runs the
        implementation of that plugin instead, whose model ``vm_orig`` must be.
        """
        self._check_operation(operation_name)
        if plugin_name is not None:
            plugin, model = (self.plugins.get_plugin_by_name(plugin_name),
                             vm_orig.resolve_imports())
        else:
            plugin, model, operation_name = self._route_to_operation(
                vm_orig.resolve_imports(), operation_name)

        operation = self._get_operation(plugin, operation_name)
        if isinstance(operation, OperationWithConfiguration):
            if configuration_file is None:
                raise ConfigurationNotFound(
                    f"The operation '{operation_name}' needs a configuration_file.")
            configuration = cast(Configuration, self.__transform_to_model_from_file(
                configuration_file, configuration=True))
            configuration.set_full(bool(is_full))
            operation.set_configuration(configuration)

        return plugin.use_operation(operation, model).get_result()

    # pylint: disable=too-many-arguments
    def use_operation_from_file(
        self,
        operation_name: str,
        file: str,
        plugin_name: Optional[str] = None,
        configuration_file: Optional[str] = None,
        is_full: Optional[bool] = False,
    ) -> Any:
        """Read a model and run an operation on it: see :meth:`use_operation_from_vm`.

        With ``plugin_name``, the model is read with a reader of that plugin."""
        self._check_operation(operation_name)
        if plugin_name is not None:
            model = self.plugins.get_plugin_by_name(plugin_name).use_transformation_t2m(file)
        else:
            model = self.__transform_to_model_from_file(file)
        return self.use_operation_from_vm(
            operation_name, model, plugin_name, configuration_file, is_full)

    def _check_operation(self, operation_name: str) -> None:
        if operation_name not in self.get_name_operations():
            raise OperationNotFound(f"No installed plugin has the operation '{operation_name}'.")

    def __transform_to_model_from_file(
        self, file: str, *, configuration: bool = False
    ) -> VariabilityModel:
        """Read a model, or a configuration: both may be '.json' files."""
        readers = [reader for plugin in self.plugins for reader in plugin.transformations
                   if issubclass(reader, TextToModel)
                   and (plugin.variability_model is Configuration) == configuration]
        return read_file(file, readers)

    def plan_operation(  # noqa: PLR0913 — as planner.plan
        self,
        operation_name: str,
        model: VariabilityModel,
        *,
        model_level: Optional[LanguageLevel] = None,
        available_models: Iterable[str] = (),
        inputs: Optional[Mapping[str, Any]] = None,
        exclude: Collection[str] = (),
    ) -> Plan:
        """Which backend the query planner chooses to run a facade operation
        (``'core_features'``) on ``model``. ``model_level`` is the model's language level, for a
        caller that already knows it; see :func:`flamapy.core.planner.plan` for the rest."""
        edges = [(m2m.get_source_extension(), m2m.get_destination_extension())
                 for m2m in self.get_transformations_m2m()]
        return plan(
            operation_name,
            source_extension=model.get_extension(),
            model_level=(model_level or model.language_level()
                         or LanguageLevel(MajorLevel.BOOLEAN)),
            n_features=model.size() or 0,
            plugins=self.plugins,
            m2m_edges=edges,
            artifact_available=lambda extension: self._is_cached(model, extension),
            available_models=available_models,
            inputs=inputs,
            exclude=exclude,
        )

    def _is_cached(self, model: VariabilityModel, extension: str) -> bool:
        try:
            plugin = self.plugins.get_plugin_by_extension(extension)
        except PluginNotFound:
            return False
        return plugin.has_cached_model(model, extension)

    def _implementations(self, operation_name: str) -> list[tuple[Plugin, Type[Operation]]]:
        """The operation classes with that name or, for a generic name, its implementations."""
        concrete = [(plugin, operation) for plugin in self.plugins
                    for operation in plugin.operations if not inspect.isabstract(operation)]
        return ([found for found in concrete if found[1].__name__ == operation_name]
                or [found for found in concrete
                    if found[1].__base__ and found[1].__base__.__name__ == operation_name])

    def _route_to_operation(
        self, model: VariabilityModel, operation_name: str
    ) -> tuple[Plugin, VariabilityModel, str]:
        """The plugin that runs the operation, the model transformed for it, and the name of
        the implementation.

        The planner chooses among the implementations of a generic name. Otherwise (the caller
        names one, or the planner knows nothing about the model) the shortest model-to-model
        chain wins, then the plugin's name, but a generic name never runs an approximate
        implementation when there are exact ones to choose from.
        """
        candidates = self._implementations(operation_name)
        descriptor = getattr(candidates[0][1], 'facade', None) if candidates else None
        if (descriptor is not None and descriptor.selectable_backend
                and candidates[0][1].__name__ != operation_name):
            if model.language_level() is not None:
                return self._route_with_planner(model, operation_name, descriptor.name)
            candidates = [found for found in candidates if found[1].exact]

        edges = [(m2m.get_source_extension(), m2m.get_destination_extension())
                 for m2m in self.get_transformations_m2m()]
        chains = shortest_chains(model.get_extension(), edges)
        reachable = [
            (len(chains[plugin.get_extension()]), plugin.name, plugin, operation)
            for plugin, operation in candidates
            # An operation-only plugin has no model of its own to transform to.
            if plugin.variability_model is not None and plugin.get_extension() in chains]
        if not reachable:
            raise NoCompatibleBackendError(
                f"No installed plugin can run '{operation_name}' on a "
                f"'{model.get_extension()}' model.")
        _, _, plugin, operation = min(reachable, key=lambda found: found[:2])
        return (plugin, self._transform_along(model, chains[plugin.get_extension()]),
                operation.__name__)

    def _route_with_planner(
        self, model: VariabilityModel, generic_name: str, facade_name: str
    ) -> tuple[Plugin, VariabilityModel, str]:
        try:
            chosen = self.plan_operation(facade_name, model)
        except NoCompatibleBackendError as error:
            names = ', '.join(sorted(
                operation.__name__ for _, operation in self._implementations(generic_name)))
            raise NoCompatibleBackendError(
                f'{error}. To run one anyway, on the part of the model it supports, name it: '
                f'{names}.') from error
        LOGGER.info("'%s' planned on %s", generic_name, chosen.rationale)
        plugin = self.plugins.get_plugin_by_name(chosen.plugin_name)
        return (plugin, self._transform_along(model, chosen.transformation_chain),
                plugin.operations.search_by_name(generic_name).__name__)

    def _transform_along(
        self, model: VariabilityModel, chain: Iterable[tuple[str, str]]
    ) -> VariabilityModel:
        for _, destination in chain:
            model = self.use_transformation_m2m(model, destination)
        return model
