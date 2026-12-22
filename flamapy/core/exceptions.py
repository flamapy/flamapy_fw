class FlamaException(Exception):
    pass


class ParsingException(FlamaException):
    """A model or configuration file could not be read."""


class PluginNotFound(FlamaException):
    pass


class OperationNotFound(FlamaException):
    pass


class TransformationNotFound(FlamaException):
    pass


class ElementNotFound(FlamaException):
    pass


class DuplicatedFeature(FlamaException):
    pass


class ConfigurationNotFound(FlamaException):
    pass


class NoCompatibleBackendError(FlamaException):
    """The planner found no installed plugin able to run an operation on a model."""


class OperationTimeout(FlamaException):
    """An asynchronously executed operation exceeded its wall-clock deadline."""
