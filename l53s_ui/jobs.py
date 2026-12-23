"""The queue between worker threads and the main thread (GUI-free, so it can be tested
without tkinter). widgets.UiJobs runs what comes out of it."""
import threading
import time
from collections import deque
from contextlib import contextmanager


class Cancelled(Exception):
    """Raised by a job that stopped because the user asked for it."""


def check_cancel(cancel):
    """Raise Cancelled if the job's cancel event (or None) is set."""
    if cancel is not None and cancel.is_set():
        raise Cancelled


@contextmanager
def swapped(owner, name, value):
    """Replace an attribute for a while. Nested uses put back what each of them has found."""
    missing = object()
    before = vars(owner).get(name, missing)
    setattr(owner, name, value)
    try:
        yield
    finally:
        if before is missing:
            delattr(owner, name)
        else:
            setattr(owner, name, before)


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


class Repeat:
    """A check that runs again and again, `every()` ms after the last one has finished.
    check(finished, wanted) starts it and has to call finished() at its end; wanted() is False
    if it was switched off meanwhile. Every start has a number, so a check that is still
    running when the user switches off and on again doesn't start a second chain."""
    FIRST_MS = 100

    def __init__(self, after, cancel, every, check):
        self._after, self._cancel, self._every, self._check = after, cancel, every, check
        self._run, self._job, self.on = 0, None, False

    def start(self):
        self.stop()
        self.on = True
        self._job = self._after(self.FIRST_MS, self._go, self._run)

    def stop(self):
        self._run += 1
        self.on = False
        if self._job is not None:
            self._cancel(self._job)
            self._job = None

    def _go(self, run):
        self._job = None
        self._check(lambda: self._finished(run), lambda: run == self._run)

    def _finished(self, run):
        if run == self._run:
            self._job = self._after(self._every(), self._go, run)
