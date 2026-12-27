"""Keeps what the user says while a session is still starting.

A session needs a few seconds until the service listens. The microphone is recorded from the
first moment on, by the listener for the wake word or by a recorder of its own, and the page
plays that sound into the session as soon as it can. It stays in memory only.
"""

import asyncio
import base64
import os
import subprocess
import threading
from collections import deque
from contextlib import suppress

from .pulse import selected_source

RATE = 16000
BLOCK = 2560  # bytes, 80 ms
LIMIT = 60 * RATE * 2 // BLOCK  # blocks kept, one minute


class Early:
    """The sound since the start. ``source`` is a pipe of the wake word, or None to record here."""

    def __init__(self, source=None, microphone="", begun=None):
        self.blocks = deque(maxlen=LIMIT)
        self.begun = begun or (lambda: None)
        self.over = threading.Event()
        self.recorder = None
        self.lock = threading.Lock()
        threading.Thread(target=self.record, args=(source, microphone), daemon=True).start()

    def record(self, source, microphone):
        try:
            if source is None:
                source = self.open(microphone)
            if source is None:
                return
            with os.fdopen(source, "rb") as sound:
                while not self.over.is_set() and len(block := sound.read(BLOCK)) == BLOCK:
                    if self.begun:
                        self.begun()
                        self.begun = None
                    with self.lock:
                        if not self.over.is_set():
                            self.blocks.append(block)
        except OSError:
            pass  # Without it the session begins to listen a little later, as before.
        finally:
            self.close()

    def open(self, microphone):
        found = selected_source((microphone or "").strip().casefold())
        with self.lock:
            if not found or self.over.is_set():
                return None
            self.recorder = subprocess.Popen(
                ["parec", f"--device={found[0]}", "--raw", "--format=s16le", f"--rate={RATE}", "--channels=1",
                 "--latency-msec=40", "--client-name=Buddy", "--stream-name=Session"],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                env={k: v for k, v in os.environ.items() if k != "OPENAI_API_KEY"},
            )
            return os.dup(self.recorder.stdout.fileno())

    @property
    def useful(self):
        """Whether there is sound, or some may still come."""
        return bool(self.blocks) or not self.over.is_set()

    async def feed(self, page):
        """Hand everything to the page until it has caught up."""
        while not self.over.is_set() or self.blocks:
            some = []
            while self.blocks and len(some) < 100:
                some.append(self.blocks.popleft())
            if some:
                sound = base64.b64encode(b"".join(some)).decode()
                if not await page.evaluate("s => window.early?.(s) ?? false", sound):
                    break
            else:
                await asyncio.sleep(0.03)
        self.drop()

    def close(self):
        """Free the microphone. What was heard so far stays."""
        with self.lock:
            self.over.set()
            recorder, self.recorder = self.recorder, None
        if recorder:
            recorder.terminate()
            with suppress(subprocess.TimeoutExpired):
                recorder.wait(2)
            recorder.stdout.close()

    def drop(self):
        """Forget everything too: it was used, or the user does not want to be heard."""
        self.close()
        self.blocks.clear()
