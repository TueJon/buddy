"""Fence queued and running input against superseded generations.

One JSON value per line. The host stamps a batch with the generation that was
current when the model started the response, never when the batch arrived.

    {"steps": [...], "epoch": 3, "id": 7}   perform, reply carries the same id
    {"steps": [...], "turn": 5, ...}        the user has spoken five phrases so far
    {"interrupt": 4}                        revoke every generation below 4
    "interrupt"                             revoke whatever is queued or running
    {"stills": 5, "focus": 1, ...}          send new sharp pictures, see stills.py
    {"cover": [x, y, width, height]}        hide Buddy's own window in them from now on
    "stop" or end of file                   revoke the desktop
"""

import json
import queue
import threading
import time
from functools import partial

from .monitors import check_targets, route
from .unseen import Unseen, check_keyboard
from .visual import PAUSE, perform, repeated, validate

# While a monitor has no picture, a click aims the keyboard for this many seconds after
# the last input. Then the user may have turned to a window that Buddy does not see.
AIMED = 5


class Fence:
    """The oldest generation still allowed to act, with a token for each epoch."""

    def __init__(self):
        self.floor = 0
        self.stamped = False
        self.token = threading.Event()

    def revoke(self, epoch=None):
        if epoch is not None:
            if type(epoch) is not int:
                raise ValueError("invalid generation")
            if epoch <= self.floor:
                return
            self.floor = epoch
            self.stamped = True
        self.token.set()
        self.token = threading.Event()

    def admit(self, batch):
        """Return a live token, or one that is already revoked."""
        epoch = batch.get("epoch") if isinstance(batch, dict) else None
        if epoch is not None:
            self.stamped = True
        # Once generations are in use, an unstamped batch can not prove its age.
        if self.stamped and (type(epoch) is not int or epoch < self.floor):
            stale = threading.Event()
            stale.set()
            return stale
        return self.token


def operate(desktop, table, limit, *, stream, emit, closed_errors=(), stills=None):
    """Serialize input for ``desktop`` while the reader thread stays responsive."""
    previous = last_token = last_turn = None
    aimed = 0  # Until when the keyboard is on a visible window, see check_keyboard.
    count = 0
    cancel = desktop.closed
    incoming = queue.Queue()

    def read():
        fence = Fence()
        try:
            for line in iter(stream.readline, b""):
                batch = json.loads(line)
                if batch == "stop" or cancel.is_set():
                    break
                if batch == "interrupt":
                    fence.revoke()
                elif isinstance(batch, dict) and "interrupt" in batch:
                    fence.revoke(batch["interrupt"])
                elif isinstance(batch, dict) and stills and ("stills" in batch or "cover" in batch):
                    stills(batch)
                else:
                    incoming.put((batch, fence.admit(batch)))
        finally:
            fence.token.set()
            cancel.set()

    threading.Thread(target=read, daemon=True).start()
    while not cancel.is_set() and (not limit or count < limit):
        try:
            batch, token = incoming.get(timeout=0.1)
        except queue.Empty:
            continue
        count += 1
        ref = {"id": batch["id"]} if isinstance(batch, dict) and "id" in batch else {}
        if token.is_set():
            if not cancel.is_set():
                emit(state="blocked", reason="superseded", **ref)
            continue
        turn = batch.get("turn") if isinstance(batch, dict) else None
        if token is not last_token or turn != last_turn:
            # A correction or a new phrase ("louder") may need the same gesture again.
            previous, last_token, last_turn = None, token, turn
            aimed = 0
        try:
            steps = validate(batch)
            missing = getattr(desktop, "missing", ())
            check_targets(desktop.tiles, steps, missing)
            # Waits at the start of the batch let time pass before its first key.
            pauses = next((i for i, s in enumerate(steps) if s["kind"] != "wait"), 0)
            typing = time.monotonic() + pauses * PAUSE
            after = missing and check_keyboard(steps, typing < aimed)
            if previous and repeated(previous, batch):
                emit(state="blocked", reason="repeated input", **ref)
                continue
            start = time.monotonic()

            def send(method, pattern, args, token=token):
                releasing = (
                    method in ("NotifyKeyboardKeycode", "NotifyPointerButton")
                    and not args[-1]
                )
                if not releasing and (cancel.is_set() or token.is_set()):
                    raise PermissionError
                desktop.send(method, pattern, args, interrupted=token)

            before, aimed = aimed, 0  # Until every step has run.
            n = perform(
                batch, send, token, keymap=table, route=partial(route, [*desktop.tiles, *missing])
            )
            if any(step["kind"] != "wait" for step in steps):
                previous = batch
                aimed = time.monotonic() + AIMED if after else 0
            else:
                aimed = before
            emit(
                state="dispatched",
                steps=n,
                ms=round(1000 * (time.monotonic() - start)),
                **ref,
            )
        except Unseen as error:
            emit(state="blocked", reason=str(error), **ref)
        except (KeyError, ValueError, TypeError, AttributeError):
            emit(state="blocked", reason="unsupported input or coordinates", **ref)
        except PermissionError:
            if token.is_set() and not cancel.is_set():
                emit(state="blocked", reason="interrupted by user", **ref)
            else:
                cancel.set()
        except closed_errors:
            cancel.set()
    cancel.set()
