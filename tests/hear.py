"""Compare what different recognizers hear in the synthetic requests. python -m tests.hear whisper MODEL | astra"""

import json
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from tests.android_life import CACHE, HEARD


def files():
    for name, rows in json.loads(HEARD.read_text()).items():
        for row in rows:
            yield CACHE / f"speech/{name}-{row['kind']}-{int(row['noise'])}.wav", row


def errors(said, heard):
    """Words wrong, missing or added, digits and case aside."""
    a, b = (re.findall(r"\w+", t.lower()) for t in (said, heard))
    line = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        last, line[0] = line[0], i
        for j, y in enumerate(b, 1):
            last, line[j] = line[j], min(line[j] + 1, line[j - 1] + 1, last + (x != y))
    return line[-1], len(a)


def main():
    if sys.argv[1] == "whisper":
        from faster_whisper import WhisperModel
        model = WhisperModel(sys.argv[2], device="cpu", compute_type="int8", cpu_threads=3)

        def hear(path):
            return " ".join(p.text.strip() for p in model.transcribe(str(path), language="de", beam_size=1)[0])
        workers = 1
    else:
        from buddy.android import listen
        from buddy.codex import Codex
        codex = Codex()
        codex.open()

        def hear(path):
            return listen(codex, path)
        workers = 3

    def one(item):
        clock = time.monotonic()
        try:
            text = heard(item[0])
        except Exception as error:
            text = f"ERROR {error}"
        with lock:
            notes[item[0].stem] = text
            store.write_text(json.dumps(notes, ensure_ascii=False, indent=1))
        return text, time.monotonic() - clock

    # Kept while it runs, so that a second call only asks for what is missing.
    store = CACHE / f"notes-{sys.argv[-1]}.json"
    notes = json.loads(store.read_text()) if store.exists() else {}
    items, lock = list(files()), threading.Lock()

    def heard(path):
        old = notes.get(path.stem, "ERROR")
        return hear(path) if old.startswith("ERROR") else old

    def one(item):
        clock = time.monotonic()
        try:
            text = heard(item[0])
        except Exception as error:
            text = f"ERROR {error}"
        with lock:
            notes[item[0].stem] = text
            store.write_text(json.dumps(notes, ensure_ascii=False, indent=1))
        return text, time.monotonic() - clock

    with ThreadPoolExecutor(workers) as pool:
        out = list(pool.map(one, items))
    total = {}
    for (path, row), (text, took) in zip(items, out):
        wrong, words = errors(row["said"], text)
        t = total.setdefault(row["noise"], [0, 0, []])
        t[0] += wrong
        t[1] += words
        t[2].append(took)
        if wrong:
            print(f"{path.stem:24} {text}")
        row["heard"] = text
    for noise, (wrong, words, took) in total.items():
        print("noise" if noise else "clean", f"{wrong}/{words} words wrong, median {sorted(took)[len(took) // 2]:.2f} s, max {max(took):.2f} s")
    if sys.argv[1] == "astra":
        codex.close()
    result = {}
    for path, row in items:
        result.setdefault(path.stem.rsplit("-", 2)[0], []).append(row)
    (CACHE / f"heard-{sys.argv[-1].replace('/', '_')}.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
