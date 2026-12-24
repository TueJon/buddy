"""Open the pictures of all monitors at once and start with those that arrive.

A monitor can deliver its first picture late, or none at all while nothing changes on it.
That must hold up neither the start nor the other monitors. So every monitor has its own
thread, and one that stays silent can still join while Buddy is running. Until then Buddy
does not act there, see ``check_targets`` and ``check_keyboard``.
"""

import queue
import threading
import time

# Seconds each attempt waits for a first picture. The last one stays open, because the
# picture may only come once something changes on that monitor.
PATIENCE = (1, 3, 8, None)
# With one picture there, the other monitors get this long before Buddy starts without them.
SETTLE = 2
# Without any picture the start ends after this time.
LIMIT = 12
SILENT = "first frame timeout"


class Opening:
    """Tries every monitor on its own until it gives a picture.

    ``view(tile, attempt)`` prepares a capture. Its ``first(seconds, closed)`` returns the
    first picture or None, with a word on the outcome, and ``close()`` ends it.
    """

    def __init__(self, tiles, view, closed, *, patience=PATIENCE, pause=0.25):
        self.tiles, self.view, self.closed = list(tiles), view, closed
        self.patience, self.pause = patience, pause
        self.log, self.views = [], []
        self.failures = [0] * len(self.tiles)
        self.arrived = queue.Queue()
        self.threads = [
            threading.Thread(target=self.follow, args=item, daemon=True)
            for item in enumerate(self.tiles)
        ]
        for thread in self.threads:
            thread.start()

    def follow(self, index, tile):
        attempt = 0
        while not self.closed.is_set():
            attempt += 1
            patience = self.patience[min(attempt, len(self.patience)) - 1]
            began, view, picture = time.monotonic(), None, None
            try:
                view = self.view(tile, attempt)
                picture, outcome = view.first(patience, self.closed)
            except Exception as error:  # One broken monitor must not end the others.
                outcome = str(error)[:200] or type(error).__name__
            if self.closed.is_set() and not picture:
                outcome = "closed"
            self.log.append(
                {
                    "monitor": index + 1,
                    "size": [tile.width, tile.height],
                    "attempt": attempt,
                    "ms": round(1000 * (time.monotonic() - began)),
                    "result": "ok" if picture else outcome,
                }
            )
            if picture:
                self.views.append(view)
                self.arrived.put((index, view, picture))
                return
            if view:
                view.close()
            if outcome != SILENT:
                self.failures[index] += 1
            extra = max(0, attempt - len(self.patience))
            self.closed.wait(min(30, self.pause * 2 ** min(extra, 10)))

    def next(self, seconds):
        """The next monitor with a picture, or None."""
        try:
            return self.arrived.get(timeout=max(0, seconds))
        except queue.Empty:
            return None

    def wait(self, settle=SETTLE, limit=LIMIT):
        """The monitors to start with. Empty when none of them gives a picture."""
        found = {}
        end = time.monotonic() + limit
        while (
            len(found) < len(self.tiles)
            and time.monotonic() < end
            and not self.closed.is_set()
        ):
            if item := self.next(min(0.1, end - time.monotonic())):
                if not found:
                    end = min(end, time.monotonic() + settle)
                found[item[0]] = item[1:]
            elif not found and min(self.failures) >= 3:
                break  # Every monitor reports errors, so there is nothing to wait for.
        if self.closed.is_set():
            raise RuntimeError("Desktop closed during capture startup")
        return found

    def close(self):
        """End every capture, once ``closed`` is set."""
        end = time.monotonic() + 2
        for thread in self.threads:
            thread.join(max(0, end - time.monotonic()))
        for view in self.views:
            view.close()


def share(desktop, opening, emit, show, *, settle=SETTLE, limit=LIMIT, **about):
    """Announce the desktop with the monitors that have a picture and let the rest join.

    ``desktop.tiles`` then holds only monitors Buddy can see, ``desktop.missing`` the others.
    The announced layout covers all of them, so a late one needs no new layout.
    """
    every = opening.tiles
    found = opening.wait(settle, limit)
    if not found:
        emit(ready=False, capture=list(opening.log))
        return False

    def sort():
        # A monitor that joins is in both lists for a moment, never in none.
        desktop.tiles = [t for i, t in enumerate(every) if i in found]
        desktop.missing = [t for i, t in enumerate(every) if i not in found]
        return [i for i in range(len(every)) if i not in found]

    missing = sort()
    emit(ready=True, capture=list(opening.log), missing=missing, **about)
    for index in sorted(found):
        show(index, *found[index])

    def join():
        while len(found) < len(every) and not desktop.closed.is_set():
            item = opening.next(0.2)
            if item and not desktop.closed.is_set():
                found[item[0]] = item[1:]
                show(*item)
                emit(missing=sort(), capture=list(opening.log))

    if missing:
        threading.Thread(target=join, daemon=True).start()
    return True
