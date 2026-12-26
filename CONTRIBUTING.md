# Contributing

Bug reports, translations and tests on other hardware help most. Please open an issue before a larger change.

```bash
uv sync --extra guest
.venv/bin/python -m unittest discover          # engine and app, offline
/usr/bin/python3 -m unittest tests.test_app tests.test_android_server  # need PyGObject
node tests/eager_rules.js                      # planner rules and locks
BUDDY_CHROME=$(command -v google-chrome) .venv/bin/python -m unittest tests.engine_checks
tests/shell_rig.sh python3 tests/rig_check.py session   # app and overlay with real clicks
tests/shell_rig.sh python3 tests/rig_check.py floating  # focus, dragging, refusals, restarts
tests/shell_rig.sh python3 tests/rig_check.py switches  # what the settings switch off
tests/shell_rig.sh python3 tests/rig_check.py ending    # more time before the end, no glow when it is off
tests/shell_rig.sh python3 tests/rig_check.py details   # the window with every question to the planner
tests/shell_rig.sh python3 tests/rig_check.py texts     # no text in the preferences is cut off, RIG_LANGUAGE=de for German
RIG_SIZE="1600x1000 1280x800" tests/shell_rig.sh python3 tests/rig_check.py everywhere  # the glow on two monitors
```

`tests/shell_rig.sh` starts a private headless GNOME Shell with its own home and bus. It cannot reach your desktop, so use it instead of trying changes on your own session. It needs `bubblewrap`, which also keeps it away from your graphics card. `engine_checks` depends on timing, run it alone.

`tests/shell_rig.sh python3 tests/key_check.py` presses real keys in that Shell, with `OUT` set to a folder for its pictures.

When a session went wrong, switch on Debug mode in the preferences and repeat it. The session then opens as a page with every picture, text and answer. `python -m buddy.report` builds that page for the newest session. Never attach one to an issue unread, it shows your screen.

`tests/service_trial.py` and `tests/eager_trial.py` call paid services with a recorded voice and a drawn screen. They need `OPENAI_API_KEY`.

- Rules that protect the user belong into the program, not only into a prompt.
- Never attach recordings of a real session to an issue. They show your screen.
- New texts need a German translation in `po/de.po`. A test checks this.
