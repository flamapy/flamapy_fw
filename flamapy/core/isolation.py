"""Run a call in a process of its own, which can always be stopped.

A thread that is inside a solver's C code cannot be interrupted. A process can be killed,
with the programs it started (d4), and the operating system takes back its memory.

The child is a fork where the platform has it: it starts at once and shares the models in
memory. Elsewhere (Windows) it is a new interpreter: the task and its arguments must be
picklable, and a script needs the ``if __name__ == '__main__'`` guard of ``multiprocessing``.
In a browser (Pyodide) there are no processes and :class:`IsolatedCall` raises.
"""
import os
import pickle
import signal
import subprocess
import sys
import threading
import time
import warnings
from collections.abc import Iterator
from typing import Any, Callable, Optional

from flamapy.core.exceptions import (
    FlamaException,
    InvalidInput,
    MemoryLimitExceeded,
    OperationCrashed,
    OperationTimeout,
)

_POLL_SECONDS = 0.05  # how often a cancellation and the deadline are looked at
_MEMORY_SECONDS = 0.25  # how often the memory is measured
_MIB = 1024 * 1024

# The names of the ways to do something that failed already, with the reason of each.
Failures = tuple[tuple[str, str], ...]
# The errors of the way it was done, and not of what was asked: another way may work.
_WORTH_ANOTHER_WAY = (MemoryLimitExceeded, OperationCrashed, MemoryError, RecursionError)


def processes_available() -> bool:
    """Whether this platform can start processes: not in a browser."""
    return sys.platform not in ('emscripten', 'wasi')


def _start_method() -> str:
    import multiprocessing  # noqa: PLC0415  pylint: disable=import-outside-toplevel
    return 'fork' if 'fork' in multiprocessing.get_all_start_methods() else 'spawn'


def shares_memory() -> bool:
    """Whether the child sees the objects of the parent as they are, also those that cannot
    be pickled (the models of the solvers)."""
    return _start_method() == 'fork'


def _check_limits(timeout: Optional[float], memory_limit_mb: Optional[float]) -> None:
    for name, value in (('timeout', timeout), ('memory_limit_mb', memory_limit_mb)):
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
            raise InvalidInput(f"The input '{name}' must be a positive number, not {value!r}.")
    if memory_limit_mb is not None and os.name != 'posix':
        raise FlamaException('memory_limit_mb is not available on this platform.')


def _group_memory(group: int) -> int:
    """Resident bytes of the processes of a group: the child and what it started."""
    if sys.platform != 'win32' and os.path.exists('/proc/self/stat'):  # Linux
        page = os.sysconf('SC_PAGE_SIZE')
        total = 0
        for entry in os.listdir('/proc'):
            if not entry.isdigit():
                continue
            try:
                with open(f'/proc/{entry}/stat', encoding='utf-8', errors='replace') as file:
                    # The name of the program, in parentheses, may have spaces.
                    fields = file.read().rpartition(')')[2].split()
            except OSError:
                continue  # it ended meanwhile
            if int(fields[2]) == group:
                total += int(fields[21]) * page
        return total
    listing = subprocess.run(['ps', '-A', '-o', 'pgid=,rss='], capture_output=True, text=True,
                             check=False).stdout
    rows = (line.split() for line in listing.splitlines())
    return sum(int(row[1]) * 1024 for row in rows if len(row) == 2 and int(row[0]) == group)  # noqa: PLR2004


def _portable(error: BaseException) -> BaseException:
    """The error itself if it survives the trip between processes, else one that says it."""
    try:
        if type(pickle.loads(pickle.dumps(error))) is type(error):
            return error
    except Exception:  # pylint: disable=broad-except
        pass
    kind = FlamaException if isinstance(error, FlamaException) else OperationCrashed
    return kind(f'{type(error).__name__}: {error}')


def _child(connection: Any, task: Callable[..., Any], args: tuple[Any, ...]) -> None:
    if sys.platform != 'win32':
        os.setsid()  # a group of its own, so that what it starts can be killed with it
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        try:
            outcome, payload = 'ok', task(*args)
            if isinstance(payload, Iterator):
                payload = list(payload)
        except BaseException as error:  # pylint: disable=broad-except
            outcome, payload = 'error', _portable(error)
    messages = [(str(item.message), item.category) for item in caught]
    try:
        connection.send((outcome, payload, messages))
    except Exception as error:  # pylint: disable=broad-except
        connection.send(('error', FlamaException(
            'The result cannot be sent from the process that computed it '
            f'({type(error).__name__}: {error}). Run the operation without limits.'), []))
    connection.close()


class IsolatedCall:
    """``task(*args)`` running in a child process since the object is created.

    ``timeout`` is the seconds it may take and ``memory_limit_mb`` the MiB of resident memory
    it may use, measured four times per second. ``label`` names it in the error messages.
    """

    def __init__(self, task: Callable[..., Any], *args: Any, timeout: Optional[float] = None,
                 memory_limit_mb: Optional[float] = None, label: str = 'The call') -> None:
        _check_limits(timeout, memory_limit_mb)
        if not processes_available():
            raise FlamaException('Time and memory limits need a separate process, and this '
                                 'platform (the browser) has none.')
        import multiprocessing  # noqa: PLC0415  pylint: disable=import-outside-toplevel
        context: Any = multiprocessing.get_context(_start_method())
        if multiprocessing.current_process().daemon:
            raise FlamaException('Time and memory limits need a separate process, and the '
                                 'workers of a multiprocessing.Pool cannot start one.')
        self._label = label
        self._timeout = timeout
        self._memory_limit_mb = memory_limit_mb
        self._next_measure = 0.0
        self.warnings: list[tuple[str, type[Warning]]] = []
        self._connection, sender = context.Pipe(duplex=False)
        self._process = context.Process(target=_child, args=(sender, task, args), daemon=True)
        self._start = time.monotonic()
        try:
            self._process.start()
        except (pickle.PicklingError, TypeError, AttributeError, RecursionError) as error:
            self._connection.close()
            raise FlamaException(
                'The model cannot be sent to a separate process on this platform '
                f'({type(error).__name__}: {error}). Run the operation without limits.'
            ) from error
        finally:
            sender.close()

    def result(self, cancel_event: Optional[threading.Event] = None) -> Any:
        """Wait for the value of the call, or raise its error.

        Raises OperationTimeout, also when ``cancel_event`` is set meanwhile;
        MemoryLimitExceeded; or OperationCrashed when the process died. The process has ended
        when this method returns. The warnings of the call are left in ``warnings``.
        """
        try:
            while not self.poll(_POLL_SECONDS):
                if cancel_event is not None and cancel_event.is_set():
                    raise OperationTimeout(f'{self._label} was cancelled.')
            return self._receive()
        finally:
            self.kill()

    def poll(self, seconds: float) -> bool:
        """Whether the call has ended, waiting up to ``seconds``. Raises when it is over a
        limit."""
        if self._connection.poll(seconds):
            return True
        if not self._process.is_alive() and not self._connection.poll(0):
            raise self._crash()
        now = time.monotonic()
        if self._timeout is not None and now - self._start > self._timeout:
            raise OperationTimeout(
                f'{self._label} did not finish within {self._timeout:g} seconds.')
        if self._memory_limit_mb is not None and now >= self._next_measure:
            used = _group_memory(self._process.pid)
            self._next_measure = time.monotonic() + _MEMORY_SECONDS
            if used > self._memory_limit_mb * _MIB:
                raise MemoryLimitExceeded(
                    f'{self._label} used {used // _MIB} MiB, over the limit of '
                    f'{self._memory_limit_mb:g} MiB.')
        return False

    def _receive(self) -> Any:
        try:
            outcome, payload, self.warnings = self._connection.recv()
        except EOFError:
            raise self._crash() from None
        if outcome == 'error':
            raise payload
        return payload

    def _crash(self) -> OperationCrashed:
        self._process.join()
        code = self._process.exitcode
        how = signal.Signals(-code).name if code is not None and code < 0 else f'code {code}'
        return OperationCrashed(
            f'{self._label} did not return a result: its process ended with {how}.')

    def kill(self) -> None:
        """Stop the process, if it is still running, and what it started."""
        if self._process.is_alive():
            if sys.platform != 'win32':
                try:
                    os.killpg(self._process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass  # it has not made its group yet, or it has just ended
            self._process.kill()
        self._process.join()
        self._connection.close()


def first_result(names: tuple[str, ...], start: Callable[[Failures], IsolatedCall], *,
                 second_after: Optional[float] = None,
                 cancel_event: Optional[threading.Event] = None) -> tuple[IsolatedCall, Any]:
    """The first result among several ways to do the same, ``names``, tried in that order.

    ``start`` begins the way that follows those it is given, which did not work. The next way
    starts when one runs out of memory or crashes and, if no result has come in
    ``second_after`` seconds, the second starts alongside the first. Any other error is about
    what was asked and is raised, and so is the deadline of the calls. Returns the call and its
    value; no process is left running.
    """
    failed: dict[str, str] = {}
    running: dict[str, IsolatedCall] = {}
    first_error: Optional[BaseException] = None
    began = time.monotonic()
    try:
        while True:
            pending = names[len(failed) + len(running):]
            late = second_after is not None and time.monotonic() - began > second_after
            if pending and (not running or (late and len(failed) + len(running) == 1)):
                slow = dict.fromkeys(running, f'no result after {second_after} s')
                running[pending[0]] = start(tuple({**failed, **slow}.items()))
            elif not running:
                raise first_error or OperationCrashed('There is nothing to run.')
            if cancel_event is not None and cancel_event.is_set():
                raise OperationTimeout('The operation was cancelled.')
            for name, call in list(running.items()):
                try:
                    if call.poll(_POLL_SECONDS / len(running)):
                        return call, call.result()
                except _WORTH_ANOTHER_WAY as error:
                    call.kill()
                    del running[name]
                    failed[name] = f'{type(error).__name__}: {error}'
                    first_error = first_error or error
    finally:
        for call in running.values():
            call.kill()
