# Buddy on Android (lab)

Say or type a request on the phone, Buddy works the phone. Not ready for everybody: a computer with ADB access does the work.

- `app/`: the phone app. Big button to speak, text field, quick settings tile, question with Yes and No, Stop. `app/build.sh` builds it without Gradle.
- `../buddy/android_server.py`: takes the request from the app. One private address, one token, one request at a time.
- `../buddy/android.py`: reads the screen, asks the planner, taps.
- `src/Reader.java`: reads the screen over ADB in about 0.2 s and types any language. `build.sh` builds it, nothing is installed on the device.

## What protects the user

- Only the apps listed for a device are read. In any other app the planner sees nothing and can only open a listed one.
- A tap on an element labelled send, call, delete, pay and the like needs a Yes. The host checks the label, not the planner. An icon without such a label is not caught.
- Silence, an unclear answer, an old answer or a changed screen counts as No.
- Passwords are never read or typed.

## Try it

1. `android/build.sh`, `android/app/build.sh`, `adb install android/app/build/buddy.apk`
2. Write `~/.config/buddy/android.json` (mode 600), see the top of `buddy/android_server.py`, and start `python -m buddy.android_server`.
3. In the app tap Verbindung and enter address and token.

## Models

The same as in the desktop app, and only named there (`buddy/providers/__init__.py`). The phone uses its planner and, for a finished recording, its check of an utterance. A test fails when phone code names a model. Speech recognition needs the OpenAI key of the desktop app.

## Speed

- Pages of the settings app open directly (`PAGES`), only those the phone has.
- When a tap completes the request, the planner names the state the element must then show. The host checks it on the element and ends without another answer.
- The connection to the phone is made while the recording is understood, and a fresh conversation waits for each request.
- An answer that takes more than 4 seconds is asked for a second time, the first one that comes counts.
- Taps go through the open screen reader.

`python -m tests.android_speed` speaks harmless requests to a real phone and shows where the time goes.

## Tests

`/usr/bin/python3 -m unittest tests.test_android tests.test_android_server` needs no device, but PyGObject. `tests/android_life.py` speaks everyday requests with synthetic voices and lets them run on emulators with invented contacts, `learn` improves `buddy/android_guide.txt` and keeps a change only if training and held-out tasks both stay as good. `tests/hear.py` shows what the recognizer hears in them.
