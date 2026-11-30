"""Convert termination signals into catchable interruptions."""

import signal
from contextlib import contextmanager


class POITermination(KeyboardInterrupt):
    """Controlled interruption requested by SIGTERM."""


def _terminate(signum, frame):
    raise POITermination("SIGTERM received")


@contextmanager
def handle_shutdown():
    previous = signal.getsignal(signal.SIGTERM)

    try:
        signal.signal(signal.SIGTERM, _terminate)
        yield
    finally:
        signal.signal(signal.SIGTERM, previous)
