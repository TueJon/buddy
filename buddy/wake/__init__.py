"""“Hey Buddy”: waits for the wake word on this computer.

A process of its own, so that a fault here never touches the app. It reads the microphone,
compares the sound of the last seconds with the wake word and forgets it again. It
transcribes nothing, stores nothing and has no network code. While the room is quiet it only
measures the volume.

After the name it hands the sound that follows to the session through the pipe ``sound``,
until the session closes it. So nothing is lost while the session starts.

python -m buddy.wake '{"microphone": "", "threshold": 0.3}'   prints one JSON line per event
"""

import json
import math
import os
import signal
import subprocess
import sys
from collections import deque
from contextlib import suppress
from pathlib import Path

from ..pulse import selected_source

MODEL = Path(__file__).with_name("hey-buddy.onnx")
RATE = 16000
CHUNK = 1280  # 80 ms, one step of the model
KEEP = 13  # steps of sound kept while it is quiet, 1 s
QUIET = 25  # steps without a voice until it only measures the volume again, 2 s
HOLD = 750  # steps of sound handed to the session at most, 1 minute
SETTLE = 25  # steps of silence the model is used to before a sound


class Gate:
    """Whether it is loud enough for a voice, against the noise of the room."""

    def __init__(self, above=8.0, least=-62.0):
        self.above, self.least = above, least
        self.noise, self.left = -50.0, 0

    def __call__(self, level):
        # The noise falls at once and rises by half a decibel per second.
        self.noise = min(level, self.noise + 0.04)
        if level > max(self.noise + self.above, self.least):
            self.left = QUIET
        self.left = max(0, self.left - 1)
        return self.left > 0


class Ear:
    """Takes 80 ms of 16 kHz samples at a time and says how much they sound like the wake word."""

    def __init__(self, model=MODEL, gate=None):
        import numpy
        import onnxruntime

        self.np = numpy
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = options.inter_op_num_threads = 1
        self.model = onnxruntime.InferenceSession(str(model), options, providers=["CPUExecutionProvider"])
        self.names = [o.name.removesuffix("_out") for o in self.model.get_outputs()[1:]]
        self.state = {
            i.name: numpy.zeros(i.shape, numpy.int64 if "int64" in i.type else numpy.float32)
            for i in self.model.get_inputs() if i.name != "chunk"
        }
        for _ in range(SETTLE):
            self.step(numpy.zeros(CHUNK, numpy.float32))
        self.fresh = self.state
        self.gate = gate or Gate()
        self.sound = deque(maxlen=KEEP)
        self.awake = False

    def hear(self, samples):
        """The score from 0 to 1, or None while it is quiet."""
        np = self.np
        samples = np.asarray(samples, np.float32) / 32768
        self.sound.append(samples)
        if not self.gate(20 * math.log10(max(float(np.sqrt(np.mean(samples**2))), 1e-6))):
            self.awake = False
            return None
        if self.awake:
            return self.step(samples)
        # Somebody began to speak. Start afresh with the moment before.
        self.awake, self.state = True, self.fresh
        return max(self.step(s) for s in self.sound)

    def step(self, samples):
        score, *state = self.model.run(None, {"chunk": samples[None], **self.state})
        self.state = dict(zip(self.names, state))
        return float(score.reshape(-1)[0])


def available():
    """Whether this Python can run the models."""
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def write(event, **more):
    print(json.dumps({"e": event, **more}), flush=True)


def hand(recorder, block, pipe):
    """What follows the name belongs to the session. It closes the pipe when it has its own."""
    with suppress(OSError), os.fdopen(pipe, "wb", buffering=0) as sound:
        for _ in range(HOLD):
            if len(block) < CHUNK * 2:
                break
            sound.write(block)
            block = recorder.stdout.read(CHUNK * 2)


def main():
    options = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    threshold = options.get("threshold", 0.3)
    try:
        ear = Ear()
    except ImportError:
        return write("error", code="missing")
    source = selected_source(options.get("microphone", "").strip().casefold())
    if not source:
        return write("error", code="microphone")
    recorder = subprocess.Popen(
        ["parec", f"--device={source[0]}", "--raw", "--format=s16le", f"--rate={RATE}",
         "--channels=1", "--latency-msec=40", "--client-name=Buddy", "--stream-name=Hey Buddy"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
    )
    # The microphone must be free as soon as the app says so, or is gone.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    parent = os.getppid()
    try:
        write("listening")
        while block := recorder.stdout.read(CHUNK * 2):
            if len(block) < CHUNK * 2 or os.getppid() != parent:
                break
            score = ear.hear(ear.np.frombuffer(block, ear.np.int16))
            if score is not None and score >= threshold:
                write("woken", score=round(score, 3))
                if options.get("sound"):
                    hand(recorder, block, options["sound"])
                return
        write("error", code="microphone")
    finally:
        recorder.kill()
        recorder.wait()
