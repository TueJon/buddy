"""The OpenAI key lives in the GNOME keyring and only reaches the engine's environment."""

import json
import os
import urllib.error
import urllib.request

import gi

from . import APP_ID
from .settings import CONFIG

try:
    gi.require_version("Secret", "1")
    from gi.repository import GLib, Secret

    SCHEMA = Secret.Schema.new(
        APP_ID, Secret.SchemaFlags.NONE, {"service": Secret.SchemaAttributeType.STRING}
    )
except (ImportError, ValueError):
    Secret = None

WHO = {"service": "openai"}


def stored():
    if not Secret:
        return None
    try:
        return Secret.password_lookup_sync(SCHEMA, WHO, None)
    except GLib.Error:
        return None


def from_file():
    """The key file of the terminal version, read in place."""
    try:
        for line in (CONFIG / "openai.env").read_text().splitlines():
            name, _, value = line.removeprefix("export ").partition("=")
            if name.strip() == "OPENAI_API_KEY":
                return value.strip().strip("\"'") or None
    except OSError:
        pass
    return None


def key():
    """The key and where it comes from."""
    for value, source in (
        (stored(), "keyring"),
        (from_file(), "file"),
        (os.environ.get("OPENAI_API_KEY"), "environment"),
    ):
        if value:
            return value, source
    return None, None


def save(value):
    if not Secret:
        return False
    try:
        return Secret.password_store_sync(
            SCHEMA, WHO, Secret.COLLECTION_DEFAULT, "Buddy · OpenAI", value, None
        )
    except GLib.Error:
        return False


def forget():
    if Secret:
        try:
            Secret.password_clear_sync(SCHEMA, WHO, None)
        except GLib.Error:
            pass


def verify(value):
    """Ask OpenAI whether the key is valid. This request is free. Call it off the main thread."""
    request = urllib.request.Request(
        "https://api.openai.com/v1/models", headers={"Authorization": "Bearer " + value}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as reply:
            json.load(reply)
            return "ok"
    except urllib.error.HTTPError as error:
        # A restricted key may not list models and still work.
        return "ok" if error.code == 403 else "refused" if error.code == 401 else "network"
    except (OSError, ValueError):
        return "network"
