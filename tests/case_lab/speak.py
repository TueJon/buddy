"""Pace of speech for every task from a free local voice. Nothing is played or transcribed. speak.py VOICE.onnx OUT.json

The words are known, only their moments are needed: the length of the voice spread over the letters, with a rest at
punctuation. The runner adds the delay of the recognizer.
"""

import json
import re
import sys
from pathlib import Path

import numpy as np
from cases import CASES
from piper import PiperVoice

voice, out = PiperVoice.load(sys.argv[1]), {}
texts = {str(c["id"]): c["say"] for c in CASES} | {c["reply"]: c["reply"] for c in CASES if c["reply"]}
for name, text in texts.items():
    chunks = list(voice.synthesize(text))
    x = np.concatenate([np.frombuffer(c.audio_int16_bytes, np.int16) for c in chunks]).astype(float)
    loud = np.flatnonzero(np.abs(x) > 400)
    length = (loud[-1] - loud[0]) / chunks[0].sample_rate * 1000
    words = re.findall(r"\S+", text)
    weights = [len(w) + 1 + (5 if re.search(r"[.,:;?!]$", w) and i < len(words) - 1 else 0) for i, w in enumerate(words)]
    ends = np.cumsum(weights) / sum(weights) * length
    out[name] = {"end": round(length), "words": [[round(e), " " + w] for e, w in zip(ends, words)]}
Path(sys.argv[2]).write_text(json.dumps(out, ensure_ascii=False))
total = sum(o["end"] for o in out.values()) / 1000
print(len(out), "spoken,", round(total), "s, words per second", round(sum(len(o["words"]) for o in out.values()) / total, 1))
