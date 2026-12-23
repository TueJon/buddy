"""Speak phrases with free local voices, transcribe them locally, apply the host's speech rules.

python -m tests.voice VOICE.onnx OUTPUT.jsonl [PHRASES.tsv] [MODEL]   once per voice
python -m tests.voice score OUTPUT.jsonl …             applies the current rules

Needs piper-tts and faster-whisper. It scores stop and correction detection on realistic
transcripts. It says nothing about a live model's hearing or its own transcription.
"""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent


def classify(texts):
    done = subprocess.run(
        ["node", HERE / "voice_rules.js"],
        input=json.dumps(texts),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(done.stdout)


def phrases(name="voice_phrases.tsv"):
    """The rules were tuned on voice_phrases.tsv. voice_heldout.tsv was only scored."""
    return [line.split("\t") for line in (HERE / name).read_text().splitlines()]


def speak(voice, text):
    """The phrase as 16 kHz mono samples."""
    import numpy

    chunks = list(voice.synthesize(text))
    raw = b"".join(c.audio_int16_bytes for c in chunks)
    pcm = ["-f", "s16le", "-ac", "1", "-ar"]
    done = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            *pcm,
            str(chunks[0].sample_rate),
            "-i",
            "-",
            *pcm,
            "16000",
            "-",
        ],
        input=raw,
        capture_output=True,
        check=True,
    )
    return numpy.frombuffer(done.stdout, numpy.int16).astype(numpy.float32) / 32768


def transcribe(path, out, table="voice_phrases.tsv", model="small"):
    from faster_whisper import WhisperModel
    from piper import PiperVoice

    whisper = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4)
    voice = PiperVoice.load(path)
    with Path(out).open("w") as f:
        for language, intent, text in phrases(table):
            if not Path(path).name.startswith(language):
                continue
            parts = whisper.transcribe(
                speak(voice, text), language=language, beam_size=1
            )[0]
            heard = " ".join(p.text.strip() for p in parts)
            row = {
                "voice": Path(path).stem,
                "language": language,
                "intent": intent,
                "said": text,
                "heard": heard,
            }
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


def score(files):
    rows = [
        json.loads(line)
        for name in files
        for line in Path(name).read_text().splitlines()
    ]
    for row, result in zip(rows, classify([r["heard"] for r in rows]), strict=True):
        row.update(result)
    for language in ("de", "en"):
        for intent in ("stop", "fix", "none"):
            cell = [
                r for r in rows if (r["language"], r["intent"]) == (language, intent)
            ]
            print(
                language,
                intent,
                *(
                    f"{name} {sum(r[key] == want for r in cell)}/{len(cell)}"
                    for name, key, want in (
                        ("judged", "result", intent),
                        ("paused", "paused", True),
                        ("ended", "result", "stop"),
                    )
                ),
            )
    for r in rows:
        if r["result"] != r["intent"]:
            print(
                r["voice"],
                "|",
                r["intent"],
                "->",
                r["result"],
                "|",
                r["said"],
                "|",
                r["heard"],
            )


if __name__ == "__main__":
    if sys.argv[1] == "score":
        score(sys.argv[2:])
    else:
        transcribe(*sys.argv[1:])
