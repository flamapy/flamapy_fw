from abc import ABC, abstractmethod
from typing import Any, Mapping, Optional

from flamapy.core.models import VariabilityModel


class Operation(ABC):
    # Whether results are exact. Approximate/estimating implementations (e.g. sharpsat
    # counting, fm's estimated configurations number) override this with False; the value
    # is reported in the OperationResult envelope (see flamapy.core.execution).
    exact: bool = True

    @classmethod
    def unsupported_input(cls, inputs: Mapping[str, Any]) -> Optional[str]:
        """Why this implementation cannot take these inputs of the facade operation, or None
        when it can. The query planner then chooses among the implementations that do.

        By default, it cannot take an input when it does not have its setter."""
        descriptor = getattr(cls, 'facade', None)
        if descriptor is None or descriptor.input_adapter is not None:
            return None
        for spec in descriptor.inputs:
            if (spec.setter is not None and inputs.get(spec.name) is not None
                    and not hasattr(cls, spec.setter)):
                return f"does not take the input '{spec.name}'"
        return None

    @abstractmethod
    def execute(self, model: VariabilityModel) -> "Operation":
        pass

    @abstractmethod
    def get_result(self) -> Any:
        pass
