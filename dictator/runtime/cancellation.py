"""The stop check of the request that the current thread serves.

Model loaders run deep below the transport and the job managers. They read the check
here when they wait, so that a canceled request does not stay in a queue.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import threading
from typing import Callable, Iterator

from .errors import CanceledError

STOP_CHECK_SECONDS = 0.2

StopCheck = Callable[[], bool]


def never_stop() -> bool:
    """Stop check for callers that always wait for the result."""
    return False


_request_stop_check: ContextVar[StopCheck] = ContextVar("dictator_request_stop_check", default=never_stop)


@contextmanager
def stop_check_scope(should_stop: StopCheck) -> Iterator[None]:
    """Use one stop check for all model loads in the context."""
    token = _request_stop_check.set(should_stop)
    try:
        yield
    finally:
        _request_stop_check.reset(token)


def request_stop_check() -> StopCheck:
    return _request_stop_check.get()


def raise_if_stopped(should_stop: StopCheck) -> None:
    if should_stop():
        raise CanceledError("dictator.runtime.canceled", "the request was canceled while it waited for a model")


@contextmanager
def cancellable_lock(lock: threading.Lock, should_stop: StopCheck) -> Iterator[None]:
    """Hold a lock. Stop the wait after a cancellation."""
    while not lock.acquire(timeout=STOP_CHECK_SECONDS):
        raise_if_stopped(should_stop)
    try:
        yield
    finally:
        lock.release()
