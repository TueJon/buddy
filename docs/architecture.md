# How it works

```mermaid
flowchart TB
  you(["You: voice, text, clicks"])
  subgraph pc["Your computer"]
    window["<b>Floating window</b><br>GNOME Shell extension<br><code>extension/</code>"]
    app["<b>App</b>, GTK 4<br>settings, keyring, history<br><code>buddy/ui/</code>"]
    service["<b>Session service</b><br>one process per session<br><code>buddy/service.py</code>"]
    engine["<b>Engine</b> in headless Chrome<br>sound, recognition, screen checks, locks<br><code>rtc.py · engine.js · providers/</code>"]
    worker["<b>Desktop worker</b><br>screens in, pointer and keys out<br><code>buddy/portal.py</code>"]
  end
  openai[["OpenAI<br>recognition · planner · check"]]
  you --> window
  window <-->|D-Bus| app
  app <-->|JSON lines| service
  service <--> engine
  engine <-->|JSON lines| worker
  engine <-->|sound, pictures, plans| openai
```

1. The worker records the screens through Mutter or the desktop portal and packs them into one picture.
2. Chrome holds the microphone and streams it to the recognizer. Words arrive while you speak.
3. Every few words `providers/eager.js` asks the planner for the next step, with the conversation, the inputs so far and the current picture. Up to two requests overlap and the first that acts makes the other one stale.
4. `engine.js` checks the target against the current picture and the worker sends the input.
5. After each finished sentence a second recognition corrects misheard words.

The application never sees sound or pictures. The key is only in the environment of the service, and the worker does not get it.

## The session service

`python -m buddy.service OPTIONS` writes one event per line and reads one command per line. The module's docstring lists them. Any other client can use it the same way. `{"demo": true}` plays a scripted session.

## The floating window

`extension/` draws it, because only the Shell can keep something on top and place it on Wayland. `window.js` is the window, `orb.js` the ball that follows the voice, `extension.js` the connection to the app, the glow and the ripple. `ui/app.py` sends what to show as one JSON `Status` and owns all wording. `Buddy.message` and `Buddy.notice` in `ui/buddy.py` decide how long something is worth reading.

**The model never sees it.** The window reports the area it covers with `Cover` whenever it moves or changes size: the full size before it grows, and the old place for another 350 ms after it moved or shrank, because the video arrives a little late. `monitors.project` turns the area into one rectangle per shared monitor, and `engine.js` paints it grey in the picture itself, so the planner, the comparison of pictures and a recording get the same. The pixels below are kept and come back at once when the window leaves. A click into the grey area is refused, and so is one at a place that was just uncovered, until the model has looked again. Only the current rectangle is lost, not the room it could grow into.

**It keeps clear of GNOME's messages.** They appear at the top centre too and take the keyboard when the pointer is there. While the window is shown they appear at the side.

**It keeps full-screen windows composed.** GNOME can hand the picture of a full-screen game straight to the monitor. The recording, which uses ordinary memory, then gets no new pictures, and nothing the Shell draws is visible. The extension prevents that from the start of a session to its end. The terminal version cannot.

**The keyboard belongs to the app Buddy types into.** The window takes it only for a click into its field or with Ctrl+Alt+Tab, never while an input of Buddy is running, and gives it back after sending, with Escape or after 25 seconds without a key. While it has the keyboard, `Typing` makes the service hold back new input. Buddy then plans again with the new words. Dragging asks for the pointer instead of grabbing it, because a grab would take the keyboard away too.

**It cannot answer itself.** Typed text and Yes or No go through the service, which refuses them while Buddy uses the pointer and keyboard and for a second after. The window then says so and puts the text back into the field.

The ripple at a click lasts 180 ms, because the engine waits until the screen rests before it looks again.

## Adding a spoken language

Add its hint to `SETTINGS` and its words for taking something back to `BACK` in `providers/__init__.py`, the stop and correction words to `speech.js`, the words that allow Enter to `SUBMIT` and the questions to `QUESTION` in `providers/eager.js`, examples to `ui/window.py` and the choice to `language_row` in `ui/welcome.py`. Without these words the locks do not work in that language.

To translate the interface, copy `po/de.po`.
