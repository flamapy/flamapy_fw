from difflib import get_close_matches
from typing import Any, Collection, Iterator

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
