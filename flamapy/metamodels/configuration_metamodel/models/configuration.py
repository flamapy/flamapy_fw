from difflib import get_close_matches
from typing import Any, Collection, Iterator, Mapping

from flamapy.core.exceptions import FlamaException
from flamapy.core.models import VariabilityModel


class Configuration(VariabilityModel):
    """A class representing a configuration in a variability model.

    A configuration is a dictionary of elements (e.g., features) with their values.
    Elements can be of any type, and their values can be also of any type.
    Normally, the values are Boolean to indicate whether the element is selected or not
    in the configuration. However, they can also be other types, such as integers, strings, lists,
    or dictionaries to represent more complex configurations (e.g., sub-configurations).

    An element with a value of `False` indicates that it is not selected, otherwise it is selected.
    For instance, a String element with a value of `None` is considered selected, but it has not
    a value assigned to it.
    If an element is not present in the configuration, it is considered undecided.

    A configuration can be partial or full.
    A full configuration considers that all elements have been decided.
    A partial configuration may have some elements undecided.
    The `is_full` attribute indicates whether the configuration is full or partial.
    """

    @staticmethod
    def get_extension() -> str:
        return 'configuration'

    def __init__(self, elements: dict[Any, Any]) -> None:
        self.elements: dict[Any, Any] = elements
        self.is_full: bool = False
        # Optional decision provenance: element -> 'user' or 'propagated'. Empty by default
        # and not part of the configuration's identity (equality/hash ignore it). Useful for
        # interactive configurators that distinguish user choices from implied decisions.
        self.provenance: dict[Any, str] = {}

    def set_full(self, is_full: bool) -> None:
        self.is_full = is_full

    def set_provenance(self, element: Any, source: str) -> None:
        """Record whether an element's value came from the user or from propagation."""
        self.provenance[element] = source

    def get_provenance(self, element: Any) -> str:
        """Return 'user', 'propagated', or 'unknown' if not recorded."""
        return self.provenance.get(element, 'unknown')

    def is_user_decision(self, element: Any) -> bool:
        return self.provenance.get(element) == 'user'

    def get_selected_elements(self) -> list[Any]:
        """Get the list of selected elements in the configuration."""
        return [e for e in self.elements if self.is_selected(e)]

    def is_selected(self, element: Any) -> bool:
        """Check if an element is selected in the configuration.

        An element is considered selected if it exists in the configuration
        and its value is not False.
        """
        return element in self.elements and (not isinstance(self.elements[element], bool) or
                                             self.elements[element])

    def check_elements(self, known: Collection[Any]) -> None:
        """Raise a FlamaException naming the elements that are not in ``known`` (the features
        of a model), with the closest known name of each."""
        max_shown = 10
        unknown = [element for element in self.elements if element not in known]
        if not unknown:
            return
        names = [str(name) for name in known]
        shown = []
        for element in unknown[:max_shown]:
            close = get_close_matches(str(element), names, n=1)
            shown.append(f"{element} (did you mean '{close[0]}'?)" if close else str(element))
        raise FlamaException(
            f"The configuration contains features that are not in the model: {', '.join(shown)}"
            f"{', ...' if len(unknown) > max_shown else ''}")

    def selections(self, known: Collection[Any]) -> dict[Any, bool]:
        """The elements as selected (True) or not (False), for an analysis of Boolean features.

        Raises a FlamaException for the elements that are not in ``known`` and for a text that
        is neither true nor false (e.g. 'maybe'). An element without a value is selected.
        """
        self.check_elements(known)
        selected: dict[Any, bool] = {}
        for element, value in self.elements.items():
            if not (value is None or isinstance(value, (bool, int, float))):
                raise FlamaException(
                    f"The configuration gives the feature '{element}' the value {value!r}: "
                    "expected true or false")
            selected[element] = value is None or bool(value)
        return selected

    def literals(self, variables: Mapping[Any, int]) -> list[int]:
        """The decisions as integers for a solver: the variable of each selected element, and
        the negated variable of each other one. The elements that a full configuration leaves
        out are not selected.

        ``variables`` has the variable of each known element. Raises as :meth:`selections`."""
        decided = self.selections(variables)
        if self.is_full:
            decided = {**dict.fromkeys(variables, False), **decided}
        return [variables[element] if selected else -variables[element]
                for element, selected in decided.items()]

    def get_value(self, element: Any) -> Any:
        return self.elements[element]

    def __eq__(self, other: object) -> bool:
        if isinstance(other, Configuration):
            return self.elements == other.elements
        return False

    def __hash__(self) -> int:
        return hash(frozenset(self.elements.items()))

    def __str__(self) -> str:
        return ', '.join([str(e) for e in self.get_selected_elements()])

    def __repr__(self) -> str:
        return f"Configuration({self.elements})"

    def __iter__(self) -> Iterator[Any]:
        return iter(self.elements)
