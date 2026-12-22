class FlamaException(Exception):
    pass


class ParsingException(FlamaException):
    """A model or configuration file could not be read."""


class MalformedModelError(ParsingException):
    """The model can be read, but it does not say which model its author meant: a repeated
    feature or attribute, a constraint on a feature that does not exist, a missing import.
    Unrelated to its satisfiability: a well-formed model may have no products."""


class InputFileNotFound(FlamaException, FileNotFoundError):
    """A model or configuration file is not there. Also a FileNotFoundError, for the code that
    catches that one."""


class InvalidInput(FlamaException):
    """An input of an operation is missing, or it is not of the type the operation takes."""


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
    """An operation did not finish before its deadline, or it was cancelled."""


class MemoryLimitExceeded(FlamaException):
    """An operation used more memory than its limit, and its process was stopped."""


class OperationCrashed(FlamaException):
    """The process that ran an operation died without a result, e.g. a solver crashed."""


class BackendBusy(FlamaException):
    """An abandoned job is still using the backend, and it cannot be interrupted."""
