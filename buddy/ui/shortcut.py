"""The global shortcut, as one of GNOME's own custom shortcuts."""

from gi.repository import Gio

BASE = "org.gnome.settings-daemon.plugins.media-keys"
PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/buddy/"


def available():
    source = Gio.SettingsSchemaSource.get_default()
    return bool(source and source.lookup(BASE, True))


def taken(accelerator):
    """The name of another custom shortcut on the same keys."""
    for path in Gio.Settings.new(BASE).get_strv("custom-keybindings"):
        if path != PATH:
            other = Gio.Settings.new_with_path(BASE + ".custom-keybinding", path)
            if other.get_string("binding").lower() == accelerator.lower():
                return other.get_string("name")
    return None


def install(accelerator, command):
    if not available():
        return False
    keys = Gio.Settings.new(BASE)
    paths = keys.get_strv("custom-keybindings")
    entry = Gio.Settings.new_with_path(BASE + ".custom-keybinding", PATH)
    if not accelerator:
        keys.set_strv("custom-keybindings", [p for p in paths if p != PATH])
        for name in ("name", "command", "binding"):
            entry.reset(name)
        return True
    entry.set_string("name", "Buddy")
    entry.set_string("command", command)
    entry.set_string("binding", accelerator)
    if PATH not in paths:
        keys.set_strv("custom-keybindings", [*paths, PATH])
    return True
