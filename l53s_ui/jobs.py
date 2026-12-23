"""The queue between worker threads and the main thread (GUI-free, so it can be tested
without tkinter). widgets.UiJobs runs what comes out of it."""
import threading
import time
from collections import deque


class Cancelled(Exception):
    """Raised by a job that stopped because the user asked for it."""


def check_cancel(cancel):
    """Raise Cancelled if the job's cancel event (or None) is set."""
    if cancel is not None and cancel.is_set():
        raise Cancelled


class CallQueue:
    """Calls posted from any thread, handed out in order by next()."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._calls = deque()
        self._late = {}                 # throttled function -> its newest call that had to wait

    def put(self, func, *args):
        """Add a call. Progress that is still waiting goes first, so the last progress
        shows up before the message or result that follows it — never after it."""
        with self._lock:
            self._release()
            self._calls.append((func, args))

    def throttled(self, func, every=0.1):
        """A version of put(func, …) for progress callbacks that fire very often. At most
        one call per `every` seconds gets through; of those in between only the newest is
        kept and delivered when the time is up (or right before the next put)."""
        state = {"next": float("-inf"), "every": every, "func": func}

        def call(*args):
            with self._lock:
                now = self._clock()
                if now >= state["next"]:
                    self._late.pop(call, None)
                    state["next"] = now + every
                    self._calls.append((func, args))
                else:
                    self._late[call] = (state, args)
        return call

    def _release(self, now=None):
        """Move waiting calls into the queue: all of them, or only those due at `now`."""
        for call, (state, args) in list(self._late.items()):
            if now is None or now >= state["next"]:
                del self._late[call]
                state["next"] = self._clock() + state["every"]
                self._calls.append((state["func"], args))

    def next(self):
        """The next (func, args), or None if nothing is ready yet."""
        with self._lock:
            self._release(self._clock())
            return self._calls.popleft() if self._calls else None

    def empty(self):
        """True if there is nothing left, not even a waiting throttled call."""
        with self._lock:
            return not self._calls and not self._late
