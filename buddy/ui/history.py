"""Past sessions as one private JSON file each."""

import json
import shutil
import time

from .settings import STATE

FOLDER = STATE / "history"
LOGS = STATE / "sessions"
KEEP = 200


def prune(logs, keep):
    """Delete all but the newest logs. A folder with sound or video stays until the user deletes it."""
    for old in sorted((p for p in logs.glob("*") if p.is_dir()), reverse=True)[keep:]:
        if not any(old.glob("*.webm")):
            shutil.rmtree(old, ignore_errors=True)


def save(record, folder=None, logs=None):
    logs = logs or (None if folder else LOGS)
    folder = folder or FOLDER
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / (time.strftime("%Y%m%d-%H%M%S", time.localtime(record["began"])) + ".json")
    path.touch(mode=0o600)
    path.write_text(json.dumps(record, ensure_ascii=False))
    for old in sorted(folder.glob("*.json"))[:-KEEP]:
        old.unlink(missing_ok=True)
    if logs:
        prune(logs, KEEP)
    return path


def load(folder=None):
    records = []
    for path in sorted((folder or FOLDER).glob("*.json"), reverse=True):
        try:
            record = json.loads(path.read_text())
            if isinstance(record.get("items"), list):
                records.append({**record, "path": str(path)})
        except (OSError, ValueError, AttributeError):
            continue
    return records


def clear(folder=None, logs=None):
    logs = logs or (None if folder else LOGS)
    for path in (folder or FOLDER).glob("*.json"):
        path.unlink(missing_ok=True)
    if logs:
        prune(logs, 0)
