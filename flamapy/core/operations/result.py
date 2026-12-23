"""The typed result envelope: an operation's value plus its provenance.

Since 3.0 this is the facade return contract: every ``FLAMAFeatureModel`` operation returns
the envelope (append ``.value``/``.unwrap()`` for the bare value); the CLI prints the value
and shows the provenance under ``-v``. Services and harnesses build it directly with
:func:`flamapy.core.execution.run_and_wrap`.
"""
from dataclasses import dataclass, field, replace
from typing import Any, Generic, Optional, TypeVar

T = TypeVar('T')


@dataclass(frozen=True)
class OperationResult(Generic[T]):
    value: T
    operation: str                       # logical operation name (facade/descriptor name)
    plugin: Optional[str] = None         # plugin that executed it
    backend: Optional[str] = None        # model extension it ran on
    exact: bool = True                   # False when there are caveats (see below)
    model_hash: Optional[str] = None     # canonical content hash of the analyzed model
    wall_time: float = 0.0               # seconds spent in execute()
    planner: Optional[str] = None        # how the backend was chosen (3.0 planner)
    cache_hit: bool = False              # artifact cache hit (3.0 cache)
    metadata: dict[str, Any] = field(default_factory=dict)
    # Why the result is not exact, one reason each; empty exactly when ``exact`` is True.
    caveats: tuple[str, ...] = ()

    def __bool__(self) -> bool:
        """An envelope is neither true nor false: ``if fm.satisfiable():``, right in 2.x, would
        hold for every model."""
        raise TypeError(
            f"The result of '{self.operation}' is an OperationResult, which is neither true nor "
            f"false: use its .value (or compare it with None).")

    def unwrap(self) -> T:
        return self.value

    def with_caveats(self, *caveats: str) -> 'OperationResult[T]':
        """This envelope with more reasons for not being exact (itself when none is given)."""
        if not caveats:
            return self
        return replace(self, exact=False, caveats=(*self.caveats, *caveats))

    def to_dict(self) -> dict[str, Any]:
        return {
            'value': self.value,
            'operation': self.operation,
            'plugin': self.plugin,
            'backend': self.backend,
            'exact': self.exact,
            'model_hash': self.model_hash,
            'wall_time': self.wall_time,
            'planner': self.planner,
            'cache_hit': self.cache_hit,
            'metadata': self.metadata,
            'caveats': list(self.caveats),
        }
