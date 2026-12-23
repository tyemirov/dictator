"""Stop checks for speech synthesis."""

from __future__ import annotations

from typing import Callable

StopCheck = Callable[[], bool]


def never_stop() -> bool:
    """Stop check for callers that always wait for the result."""
    return False
