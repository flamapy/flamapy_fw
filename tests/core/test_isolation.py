import os
import signal
import subprocess
import sys
import threading
import time
import warnings

import pytest

from flamapy.core import isolation
from flamapy.core.exceptions import (
    FlamaException,
    InputFileNotFound,
    InvalidInput,
    MemoryLimitExceeded,
    OperationCrashed,
    OperationTimeout,
)
from flamapy.core.isolation import IsolatedCall, first_result

posix = pytest.mark.skipif(os.name != 'posix', reason='process groups and signals')


def _double(value):
    return 2 * value


def _raise(error):
    raise error


def _warn():
    warnings.warn('careful', DeprecationWarning, stacklevel=1)
    return 'done'


def _spin():
    while True:
        pass


def _eat():
    blocks = []
    while True:
        blocks.append(bytearray(os.urandom(1024)) * 10240)
        time.sleep(0.01)


def _start_a_program(path):
    program = subprocess.Popen(['sleep', '60'])
    path.write_text(str(program.pid))
    program.wait()


def _die():
    os.kill(os.getpid(), signal.SIGKILL)


def _alive(pid):
    state = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True,
                           text=True, check=False).stdout.strip()
    return bool(state) and not state.startswith('Z')


def test_the_value_and_the_warnings_come_back():
    assert IsolatedCall(_double, 21, timeout=30).result() == 42
    call = IsolatedCall(_warn)
    assert call.result() == 'done'
    assert call.warnings == [('careful', DeprecationWarning)]


def test_a_generator_comes_back_as_a_list():
    assert IsolatedCall(iter, [1, 2], timeout=30).result() == [1, 2]


def test_errors_keep_their_type():
    for error in (InputFileNotFound('no file'), KeyError('key')):
        with pytest.raises(type(error)) as caught:
            IsolatedCall(_raise, error, timeout=30).result()
        assert caught.value.args == error.args


def test_the_deadline_stops_a_loop():
    start = time.monotonic()
    call = IsolatedCall(_spin, timeout=0.3, label="'spin'")
    with pytest.raises(OperationTimeout, match="'spin' did not finish within 0.3 seconds"):
        call.result()
    assert time.monotonic() - start < 5
    assert not call._process.is_alive()


def test_a_cancellation_stops_a_loop():
    event = threading.Event()
    threading.Timer(0.2, event.set).start()
    with pytest.raises(OperationTimeout, match='cancelled'):
        IsolatedCall(_spin).result(event)


@posix
def test_the_memory_limit_stops_the_process():
    with pytest.raises(MemoryLimitExceeded, match='over the limit of 300 MiB'):
        IsolatedCall(_eat, timeout=60, memory_limit_mb=300).result()


@posix
def test_the_programs_it_started_are_stopped_too(tmp_path):
    path = tmp_path / 'pid'
    call = IsolatedCall(_start_a_program, path, timeout=30)
    while not path.is_file() or not path.read_text():
        time.sleep(0.02)
    pid = int(path.read_text())
    assert _alive(pid)
    call.kill()
    deadline = time.monotonic() + 5
    while _alive(pid) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert not _alive(pid)


@posix
def test_a_dead_process_is_reported():
    with pytest.raises(OperationCrashed, match='SIGKILL'):
        IsolatedCall(_die, timeout=30).result()
    with pytest.raises(OperationCrashed, match='code 3'):
        IsolatedCall(os._exit, 3, timeout=30).result()


@pytest.mark.parametrize('limits', [
    {'timeout': 0}, {'timeout': -1}, {'timeout': '5'}, {'memory_limit_mb': 0}])
def test_limits_must_be_positive_numbers(limits):
    with pytest.raises(InvalidInput):
        IsolatedCall(_double, 1, **limits)


def test_a_result_that_cannot_be_sent():
    with pytest.raises(FlamaException, match='cannot be sent'):
        IsolatedCall(threading.Lock, timeout=30).result()


def test_a_platform_without_processes(monkeypatch):
    monkeypatch.setattr(sys, 'platform', 'emscripten')
    assert not isolation.processes_available()
    with pytest.raises(FlamaException, match='separate process'):
        IsolatedCall(_double, 1, timeout=1)


def _way(name):
    return {'crash': (_die,), 'slow': (_spin,), 'good': (_double, 21),
            'wrong': (_raise, InvalidInput('wrong'))}[name.rstrip('123')]


def _first(*names, timeout=30, **options):
    given = []

    def start(failed):
        given.append(failed)
        return IsolatedCall(*_way(names[len(given) - 1]), timeout=timeout)
    return given, lambda: first_result(names, start, **options)[1]


@posix
def test_the_next_way_is_tried_after_a_crash():
    given, run = _first('crash', 'good')
    assert run() == 42
    assert given[0] == () and given[1][0][0] == 'crash' and 'SIGKILL' in given[1][0][1]


@posix
def test_the_first_error_is_raised_when_no_way_works():
    with pytest.raises(OperationCrashed, match='SIGKILL'):
        _first('crash1', 'crash2')[1]()


def test_an_error_of_the_call_is_not_retried():
    given, run = _first('wrong', 'good')
    with pytest.raises(InvalidInput):
        run()
    assert len(given) == 1


def test_the_second_way_starts_when_the_first_is_slow():
    given, run = _first('slow', 'good', second_after=0.2)
    assert run() == 42
    assert given[1] == (('slow', 'no result after 0.2 s'),)
    given, run = _first('good', 'slow', second_after=20)
    assert run() == 42 and len(given) == 1


def test_the_deadline_ends_every_way():
    start = time.monotonic()
    with pytest.raises(OperationTimeout, match='within 0.5 seconds'):
        _first('slow1', 'slow2', 'good', timeout=0.5, second_after=0.2)[1]()
    assert time.monotonic() - start < 5
