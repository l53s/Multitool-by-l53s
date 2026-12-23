"""Animation math (GUI-free): easing, interpolation, tweens, and the bookkeeping of page
switches. widgets.Animator drives it with Tk's timer."""
from .colors import mix

SPEEDS = {"fast": 0.7, "normal": 1.0, "relaxed": 1.3, "off": 0.0}


def ease_out_cubic(t):
    return 1 - (1 - t) ** 3


def ease_in_out_cubic(t):
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out_back(t):
    """Overshoots the target by just under 4 % before it settles."""
    c = 1.02
    return 1 + (c + 1) * (t - 1) ** 3 + c * (t - 1) ** 2


def lerp_time(t):
    """No easing."""
    return t


def lerp(a, b, t):
    return a + (b - a) * t


def lerp_color(hex_a, hex_b, t):
    return mix(hex_a, hex_b, max(0.0, min(1.0, t)))


def duration(ms, speed):
    """Milliseconds for the chosen speed setting; 0 means: jump to the end."""
    return ms * SPEEDS.get(speed, 1.0)


class Tween:
    """A value on its way from start to end. Depends only on the time passed in, so a slow
    frame skips ahead instead of stretching the animation. duration is in seconds."""

    def __init__(self, start, end, duration, easing=ease_out_cubic, start_time=0.0):
        self.start, self.end, self.duration = start, end, duration
        self.easing, self.start_time = easing, start_time

    def _t(self, now):
        if self.duration <= 0:
            return 1.0
        return max(0.0, min(1.0, (now - self.start_time) / self.duration))

    def value(self, now):
        t = self._t(now)
        return self.end if t >= 1 else lerp(self.start, self.end, self.easing(t))

    def done(self, now):
        return self._t(now) >= 1


class ViewSwitch:
    """Which view is on screen while the user may switch faster than the transition runs.
    request() starts a switch; its commit() only works for the newest one and names every
    view that has to go, so no half-placed view can remain."""

    def __init__(self):
        self.target = None
        self.placed = set()
        self._token = 0

    def request(self, view):
        self.target = view
        self._token += 1
        return self._token

    def current(self, token):
        return token == self._token

    def commit(self, token):
        """Returns the views to hide, or None if a newer switch has taken over."""
        if token != self._token:
            return None
        gone = self.placed - {self.target}
        self.placed = {self.target}
        return gone


def wheel_pixels(units, per_notch):
    """customtkinter's scrollbar reports 3 "units" for one notch of the wheel → pixels."""
    return units / 3 * per_notch


class ScrollTarget:
    """Where a view is to be scrolled. Everything that comes in while a step is being painted
    only changes the target, so however fast the wheel turns there is one step at a time, and
    it goes to the newest target. Positions are whole pixels."""

    def __init__(self):
        self.target = None

    def by(self, pixels, now, most):
        """Further by so many pixels, counted from where it is already heading."""
        self.to((now if self.target is None else self.target) + pixels, most)

    def to(self, y, most):
        self.target = round(max(0, min(y, most)))

    def take(self):
        """The position for the next step, or None if there is nothing to do."""
        target, self.target = self.target, None
        return target


class Settled:
    """Decides when a layout stands still: the same signature in two rounds in a row with no
    layout job open — or the time is up, so that a restless page can't hold up the switch."""

    def __init__(self, limit, now):
        self.end = now + limit
        self._last = None

    def look(self, signature, busy, now):
        same, self._last = signature == self._last and not busy, signature
        return same or now >= self.end


class PictureBudget:
    """Whether this PC takes the picture for a page switch fast enough. The limit is the time
    for a full HD picture; the best of the last tries counts, so one hiccup changes nothing."""
    SECONDS, PIXELS = 0.030, 1920 * 1080

    def __init__(self):
        self._costs = []

    def note(self, pixels, seconds):
        self._costs = [*self._costs[-3:], seconds / max(1, pixels)]

    def allowed(self):
        return len(self._costs) < 2 or min(self._costs) * self.PIXELS <= self.SECONDS


def flow(widths, room, gap):
    """Put items next to each other and into a new line where the room ends.
    Returns the lines as lists of x positions."""
    lines, x = [[]], 0
    for w in widths:
        if lines[-1] and x + w > room:
            lines.append([])
            x = 0
        lines[-1].append(x)
        x += w + gap
    return lines


class HoverState:
    """Which one of several items is lit by the pointer. Every change returns the items to
    repaint and how: {item: "rest" | "hover"}. alive(item) is False for destroyed ones."""

    def __init__(self, items=(), alive=lambda item: True):
        self.alive = alive
        self.hovered = None
        self.set_items(items)

    def set_items(self, items):
        self.items = {i: None for i in items if self.alive(i)}     # a dict keeps the order
        if self.hovered not in self.items:
            self.hovered = None

    def move(self, now):
        """The pointer is over the item now (None: over none of them)."""
        old, self.hovered = self.hovered, now if now in self.items and self.alive(now) else None
        return self.targets([old, self.hovered]) if old != self.hovered else {}

    def targets(self, items):
        return {i: "hover" if i == self.hovered else "rest" for i in items if i in self.items and self.alive(i)}
