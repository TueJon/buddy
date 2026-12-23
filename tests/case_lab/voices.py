"""Speak every task with voices of the OpenAI API, about ten cents in total. voices.py OUT"""

import json
import os
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from cases import CASES

out = Path(sys.argv[1])
VOICES = ["ash", "coral", "sage", "onyx", "nova", "echo", "ballad"]
HOW = "Sprich wie ein junger Österreicher, der seinem Computer nebenbei etwas ansagt: locker, zügig, leicht österreichisch gefärbt, mit kleinen natürlichen Pausen. Nicht vorlesen."
texts = {str(c["id"]): c["say"] for c in CASES} | {"yes1": "Ja, abschicken.", "yes2": "Ja, löschen."}


def one(item):
    k, (name, text) = item
    file = out / f"{name}.wav"
    if file.exists():
        return
    body = {"model": "gpt-4o-mini-tts", "voice": VOICES[k % len(VOICES)], "input": text, "instructions": HOW, "response_format": "wav"}
    request = urllib.request.Request("https://api.openai.com/v1/audio/speech", json.dumps(body).encode(), {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"], "Content-Type": "application/json"})
    file.write_bytes(urllib.request.urlopen(request, timeout=60).read())


with ThreadPoolExecutor(8) as pool:
    list(pool.map(one, enumerate(texts.items())))
(out / "texts.json").write_text(json.dumps(texts, ensure_ascii=False))
size = sum(f.stat().st_size for f in out.glob("*.wav")) / 48000
print(len(list(out.glob("*.wav"))), "spoken,", round(size), "s, about $", round(size / 60 * 0.015, 2))
