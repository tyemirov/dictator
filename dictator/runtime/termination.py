"""End of the model servers with the Dictator program.

A model server has its own process group, so it does not end with Dictator. Its owner registers an
action that stops it. The actions run at a normal exit and after a termination signal.
"""

from __future__ import annotations

import atexit
import os
import signal
from typing import Callable

ExitAction = Callable[[], None]
_exit_actions: list[ExitAction] = []


def add_exit_action(action: ExitAction) -> None:
    _exit_actions.append(action)


def remove_exit_action(action: ExitAction) -> None:
    if action in _exit_actions:
        _exit_actions.remove(action)


@atexit.register
def run_exit_actions() -> None:
    for action in tuple(_exit_actions):
        action()


def exit_on_termination() -> None:
    """Make SIGTERM stop the model servers and then end the program.

    A normal exit is not sufficient, because Python first completes all jobs in the queues.
    """

    def end(_number: int, _frame: object) -> None:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)  # A second signal must not interrupt the actions.
        try:
            run_exit_actions()
        finally:
            os._exit(128 + signal.SIGTERM)

    signal.signal(signal.SIGTERM, end)
