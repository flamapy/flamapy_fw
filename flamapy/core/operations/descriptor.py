"""Self-describing metadata for operations, so the facade/CLI/REST can be *derived* from the
installed operations instead of hand-written.

An operation interface (or a bespoke concrete operation) declares a class attribute ``facade`` of
type :class:`OperationDescriptor`. It states the operation's stable public name, which backend it
runs on, its inputs (and how to wire them), and optional input/result adapters for the few
operations whose facade method is not a plain ``set params -> execute``. Concrete backend
implementations inherit the descriptor from their interface, so there is exactly one descriptor
per *logical* operation.
"""
from dataclasses import dataclass
from numbers import Integral, Real
from os import PathLike
from typing import Any, Callable, Iterable, Optional

from flamapy.core.exceptions import InvalidInput
from flamapy.core.models import VariabilityModel

# What each declared input type accepts, and how to call it in an error message.
_ACCEPTED: dict[Any, tuple[tuple[type, ...], str]] = {
    str: ((str,), 'a string'),
    int: ((Integral,), 'an integer'),
    float: ((Real,), 'a number'),
    bool: ((bool,), 'True or False'),
}


@dataclass(frozen=True)
class Input:
    """One input of a facade operation and how to feed it to the underlying operation."""

    name: str
    type: Any = str                   # a type or typing special form (e.g. Any), for CLI/REST
    default: Any = None
    required: bool = False
    setter: Optional[str] = None      # operation setter for the value, e.g. 'set_sample_size'
    kind: str = 'scalar'              # 'scalar' | 'configuration' | 'file' (CLI/REST marshalling)
    keyword_only: bool = False        # after ``backend`` in the facade, given only by name

    def check(self, value: Any) -> None:
        """Raise InvalidInput when ``value`` cannot be this input. A type that is not one of
        str, int, float and bool (e.g. ``Any``) is left to the operation."""
        if value is None:
            if self.required:
                raise InvalidInput(f"The input '{self.name}' is required, and it is None.")
            return
        if self.kind == 'scalar':
            accepted, expected = _ACCEPTED.get(self.type, ((object,), ''))
        elif self.kind == 'configuration':
            accepted = (str, PathLike, dict, VariabilityModel)
            expected = 'the path of a configuration file, a {feature: value} mapping or a ' \
                       'Configuration'
        else:
            accepted, expected = (str, PathLike), 'the path of a file'
        # bool is a subclass of int, but True is not a number of features.
        is_bool = isinstance(value, bool) and self.type in (int, float) and self.kind == 'scalar'
        if is_bool or not isinstance(value, accepted):
            raise InvalidInput(f"The input '{self.name}' must be {expected}, not {value!r}.")


@dataclass(frozen=True)
class OperationDescriptor:
    """Everything the facade/CLI/REST need to expose an operation without hand-written code."""

    name: str                                     # stable public (facade/CLI/REST) name
    operation: str                                # name passed to DiscoverMetamodels.use_operation
    kind: str = 'operation'                       # 'operation' | 'producer' | 'transformer'
    default_backend: Optional[str] = None         # None => runs directly on the feature model
    backends: Optional[tuple[str, ...]] = None    # allowed backends (None => any implementer)
    selectable_backend: bool = False              # facade exposes a backend= kwarg (else fixed)
    streaming: bool = False                       # implementation(s) can yield results lazily
    inputs: tuple[Input, ...] = ()
    # For the ~12 non-uniform methods: custom wiring / result reshaping. When absent, the generic
    # "call each Input.setter, then execute, then get_result" path is used.
    input_adapter: Optional[Callable[..., Any]] = None
    result_adapter: Optional[Callable[[Any], Any]] = None
    doc: str = ''
    returns: str = 'Any'                          # return annotation (source text) for the stub

    @property
    def needs_backend(self) -> bool:
        return self.default_backend is not None


# Optional: an implementation without the setter is not used in the calls that give it.
PARTIAL_CONFIGURATION = Input(
    'partial_configuration_path', str, default=None, kind='configuration',
    setter='set_partial_configuration', keyword_only=True)
PARTIAL_CONFIGURATION_DOC = (
    '\n\n``partial_configuration_path`` keeps only the configurations that include a partial one:\n'
    'the path of a configuration file, a {feature: value} mapping or a Configuration.')


def collect_descriptors(operations: Iterable[type]) -> dict[str, OperationDescriptor]:
    """Collect the ``facade`` descriptors from a set of operation classes, keyed by public name.

    Concrete backend operations inherit their interface's descriptor, so several classes may yield
    the same descriptor; they are de-duplicated by ``descriptor.name`` (first one wins).
    """
    descriptors: dict[str, OperationDescriptor] = {}
    for operation in operations:
        descriptor = getattr(operation, 'facade', None)
        if isinstance(descriptor, OperationDescriptor):
            descriptors.setdefault(descriptor.name, descriptor)
    return descriptors
