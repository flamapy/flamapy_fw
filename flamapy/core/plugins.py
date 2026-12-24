import logging
import os
from collections import UserList
from inspect import signature
from importlib.metadata import PackageNotFoundError, version as metadata_version
from pathlib import Path
from types import ModuleType
from typing import Any, Callable, Iterable, Optional, Type, cast

from flamapy.core import cache
from flamapy.core.exceptions import (
    FlamaException,
    InputFileNotFound,
    OperationNotFound,
    ParsingException,
    PluginNotFound,
    TransformationNotFound,
)
from flamapy.core.manifest import PluginManifest, synthesized_manifest
from flamapy.core.models import VariabilityModel
from flamapy.core.operations import Operation
from flamapy.core.transformations import (
    CacheableModelToModel,
    TextToModel,
    Transformation,
    ModelToText,
    ModelToModel,
)
from flamapy.core.utils import filename_matches_extension


def read_file(path: str, readers: Iterable[Type[TextToModel]],
              **options: Any) -> VariabilityModel:
    """Read ``path`` with the reader whose extension matches it, the most specific one if
    several do (e.g. 'uvl.json' over 'json').

    Whatever a reader fails with on a malformed file (a JSON or XML error, a missing key)
    is raised as a ParsingException that names the file, and a file that is not there as an
    InputFileNotFound.

    ``options`` are keyword arguments for the reader (e.g. ``allow_malformed_model``); a reader
    that does not declare one of them is called without it.
    """
    readers = list(readers)
    name = os.path.basename(path)  # not the folder: the message may reach a remote client
    matching = [reader for reader in readers
                if filename_matches_extension(path, reader.get_source_extension())]
    if not matching:
        extensions = sorted({reader.get_source_extension() for reader in readers})
        raise TransformationNotFound(
            f"No installed reader for '{name}': the known extensions are "
            f"{', '.join(extensions) or 'none'}")
    reader = max(matching, key=lambda candidate: len(candidate.get_source_extension()))
    try:
        accepted = signature(reader.__init__).parameters
        return reader(path, **{name: value for name, value in options.items()
                               if name in accepted}).transform()
    except FlamaException:
        raise
    except FileNotFoundError as exc:
        raise InputFileNotFound(f"There is no file '{name}'") from exc
    except OSError as exc:
        raise ParsingException(f"'{name}' cannot be read ({exc.strerror or exc})") from exc
    except Exception as exc:
        raise ParsingException(
            f"'{name}' is not a valid {reader.get_source_extension()} file "
            f"({type(exc).__name__}: {exc})") from exc


class Transformations(UserList[Type[Transformation]]):
    data: list[Type[Transformation]]


class Operations(UserList[Type[Operation]]):
    data: list[Type[Operation]]

    def search_by_name(self, name: str) -> Type[Operation]:
        candidates: filter[Type[Operation]] = filter(
            lambda op: name in [op.__name__, op.__base__.__name__ if op.__base__ else ""], self.data
        )

        operation = next(candidates, None)
        if not operation:
            raise OperationNotFound(f"Operation '{name}' not found.")
        return operation


class Plugin:
    def __init__(self, module: ModuleType, entry_point_name: "str | None" = None) -> None:
        self.module: ModuleType = module
        # Since 3.0 the entry-point name is the canonical plugin name ('pysat', 'bdd',
        # ...); the module-derived name ('pysat_metamodel', ...) remains a lookup alias.
        self.entry_point_name = entry_point_name
        self.variability_model: VariabilityModel = None  # type: ignore
        self.operations: Operations = Operations()
        self.transformations: Transformations = Transformations()

    def __get_transformation(
        self, filter_transformation: Callable[..., bool]
    ) -> Type[Transformation]:
        candidates = filter(filter_transformation, self.transformations)
        transformation = next(candidates, None)
        if not transformation:
            raise TransformationNotFound(f"The '{self.name}' plugin has no such transformation.")
        return transformation

    def append_operation(self, operation: Type[Operation]) -> None:
        self.operations.append(operation)

    def append_transformations(self, transformation: Type[Transformation]) -> None:
        self.transformations.append(transformation)

    def get_operation(self, name: str) -> Operation:
        operation = self.operations.search_by_name(name)
        return operation()

    def use_operation(self, operation: Operation, src: VariabilityModel) -> Operation:
        return operation.execute(model=src)

    def use_transformation_t2m(self, src: str, **options: Any) -> VariabilityModel:
        candidates = [transformation for transformation in self.transformations
                      if issubclass(transformation, TextToModel)]
        return read_file(src, candidates, **options)

    def use_transformation_m2t(self, src: VariabilityModel, dst: str) -> str:
        # Prefer the most specific matching extension (e.g. 'uvl.json' over 'json').
        candidates = [
            transformation
            for transformation in self.transformations
            if issubclass(transformation, ModelToText)
            and filename_matches_extension(dst, transformation.get_destination_extension())
        ]
        if not candidates:
            extensions = sorted({t.get_destination_extension() for t in self.transformations
                                 if issubclass(t, ModelToText)})
            raise TransformationNotFound(
                f"The '{self.name}' plugin cannot write '{dst}': it writes "
                f"{', '.join(extensions) or 'no text format'}")
        transformation = max(candidates, key=lambda t: len(t.get_destination_extension()))
        result = transformation(path=dst, source_model=src)
        return result.transform()

    def __m2m_transformation(self, src: VariabilityModel, dst: str) -> ModelToModel:
        def filter_transformations(transformation: Type[Transformation]) -> bool:
            return (
                issubclass(transformation, ModelToModel)
                and transformation.get_destination_extension() == dst
                and transformation.get_source_extension() == src.get_extension()
            )

        transformation_class: Type[ModelToModel] = cast(
            Type[ModelToModel], self.__get_transformation(filter_transformations)
        )
        return transformation_class(src)

    def use_transformation_m2m(self, src: VariabilityModel, dst: str) -> VariabilityModel:
        transformation = self.__m2m_transformation(src, dst)
        if isinstance(transformation, CacheableModelToModel) and cache.enabled():
            return self.__transform_with_cache(transformation, src, dst)
        return transformation.transform()

    def has_cached_model(self, src: VariabilityModel, dst: str) -> bool:
        """Whether :meth:`use_transformation_m2m` would load its result from the artifact
        cache: with the current options, format and plugin version, not any artifact."""
        if not cache.enabled():
            return False
        try:
            transformation = self.__m2m_transformation(src, dst)
        except FlamaException:
            return False  # no such transformation, or its options are not valid
        if not isinstance(transformation, CacheableModelToModel):
            return False
        path = self.__artifact_path(transformation, src, dst)
        return path is not None and path.is_file()

    def __artifact_path(
        self, transformation: "CacheableModelToModel", src: VariabilityModel, dst: str
    ) -> Optional[Path]:
        model_hash = src.canonical_hash()
        if model_hash is None:
            return None
        key = cache.artifact_key(
            model_hash, dst, transformation.cache_options(),
            transformation.artifact_format_version, self.__version())
        return cache.artifact_path(model_hash, dst, key, transformation.artifact_suffix)

    def __transform_with_cache(
        self, transformation: "CacheableModelToModel", src: VariabilityModel, dst: str
    ) -> VariabilityModel:
        path = self.__artifact_path(transformation, src, dst)
        if path is None:
            return transformation.transform()
        artifact = cache.lookup(path)
        if artifact is not None:
            try:
                model = transformation.load_artifact(str(artifact), src)
                # Read by the facade into OperationResult.cache_hit.
                model._flamapy_cache_hit = True  # type: ignore[attr-defined]  # pylint: disable=protected-access
                return model
            except Exception:  # pylint: disable=broad-except
                logging.getLogger('flamapy.cache').exception(
                    'Corrupt cache artifact %s; recomputing', artifact)
        model = transformation.transform()
        cache.store(path, lambda temporary: transformation.dump_artifact(model, temporary))
        return model

    def __version(self) -> str:
        # Best effort: flamapy plugin distributions follow flamapy-<manifest name>
        # (flamapy-bdd, flamapy-dnnf, ...). Unknown => '0'; the artifact_format_version
        # still guards against incompatible artifact formats.
        try:
            return metadata_version(f'flamapy-{self.manifest.name}')
        except PackageNotFoundError:
            return '0'

    def get_extension(self) -> str:
        return self.variability_model.get_extension()

    @property
    def name(self) -> str:
        """The canonical plugin name: the entry-point name when registered through one."""
        return self.entry_point_name or self.module_name

    @property
    def module_name(self) -> str:
        """The legacy module-derived name (kept as a lookup alias through 3.x)."""
        return self.module.__name__.split(".")[-1]

    @property
    def manifest(self) -> PluginManifest:
        """The plugin's declared MANIFEST, or a conservative synthesized default."""
        declared = getattr(self.module, "MANIFEST", None)
        if isinstance(declared, PluginManifest):
            return declared
        extension = (self.variability_model.get_extension()
                     if self.variability_model is not None else None)
        return synthesized_manifest(self.name, extension)

    def get_stats(self) -> dict[str, Any]:
        return {
            "amount_operations": len(self.operations),
            "amount_transformations": len(self.transformations),
            "variability_model": bool(self.variability_model),
        }


class Plugins(UserList[Plugin]):
    data: list[Plugin]

    def __get_plugin_by_filter(self, plugin_filter: Callable[[Plugin], bool],
                               wanted: str) -> Plugin:
        candidates = filter(plugin_filter, self.data)
        try:
            plugin = next(candidates)
        except StopIteration:
            raise PluginNotFound(
                f"No installed plugin {wanted}: the installed ones are "
                f"{', '.join(self.get_plugin_names()) or 'none'}") from None
        return plugin

    def get_plugin_by_name(self, name: str) -> Plugin:
        def plugin_filter(plugin: Plugin) -> bool:
            # The module-derived name is accepted as an alias through 3.x.
            return name in (plugin.name, plugin.module_name)

        return self.__get_plugin_by_filter(plugin_filter, f"is called '{name}'")

    def get_plugin_by_variability_model(self, variability_model: VariabilityModel) -> Plugin:
        # Prefer the plugin whose model class matches exactly: model classes may subclass
        # another plugin's (e.g. DiagnosisModel extends PySATModel), and an isinstance-only
        # match would then depend on plugin discovery order.
        def exact_filter(plugin: Plugin) -> bool:
            return type(variability_model) is plugin.variability_model

        def subclass_filter(plugin: Plugin) -> bool:
            # A plugin may have only operations or transformations, without a model of its own.
            return (plugin.variability_model is not None
                    and isinstance(variability_model, plugin.variability_model))  # type: ignore

        wanted = f"handles {type(variability_model).__name__} models"
        try:
            return self.__get_plugin_by_filter(exact_filter, wanted)
        except PluginNotFound:
            return self.__get_plugin_by_filter(subclass_filter, wanted)

    def get_plugin_by_extension(self, extension: str) -> Plugin:
        def plugin_filter(plugin: Plugin) -> bool:
            return (plugin.variability_model is not None
                    and extension == plugin.get_extension())

        return self.__get_plugin_by_filter(plugin_filter, f"handles '{extension}' models")

    def get_plugin_names(self) -> list[str]:
        return [plugin.name for plugin in self.data]

    def get_variability_models(self) -> list[VariabilityModel]:
        return [plugin.variability_model for plugin in self.data]

    def get_operations_by_plugin_name(self, plugin_name: str) -> Operations:
        try:
            plugin = self.get_plugin_by_name(plugin_name)
            return plugin.operations
        except PluginNotFound:
            return Operations()

    def get_stats(self) -> dict[str, Any]:
        stats: dict[str, Any] = {"amount_plugins": len(self.data)}
        for plugin in self.data:
            stats[plugin.name] = plugin.get_stats()
        return stats
