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

1. The worker records the screens through Mutter or the desktop portal and packs them into one picture. Mutter can put a window that fills a monitor on it past the compositor, and a recorded monitor then gives no picture. So Buddy records each monitor as an area of the desktop, which always gives one (`gnome.py`). Only a monitor whose current mode Mutter does not list is still recorded as a monitor, because its size is not known. The portal only knows monitors, so there the extension keeps every window composed during a session of the app. `buddy-terminal --pick` does without that, because the extension hears nothing of it. The worker opens all screens at the same time (`startup.py`). A screen that gives no picture does not hold up the others: it stays dark, the worker refuses input there (`unseen.py`), and it joins as soon as its first picture arrives.
2. Chrome holds the microphone and streams it to the recognizer. Words arrive while you speak. The connection takes a few seconds, and the user does not wait for it: `early.py` records from the first moment on, or takes over the sound after the wake word from its listener. Once the call stands, `early.js` plays it into the call a quarter faster at the same pitch and with shorter pauses, until it has caught up. In the next pause the microphone itself takes over. The planner warms up meanwhile, and the first plan waits for it.
3. Every few words `providers/eager.js` asks the planner for the next step, with the conversation, the inputs so far and the current picture of the screens. Up to two requests overlap and the first that acts makes the other one stale.
4. `eager.js` judges what the step sets off. A step that deletes, buys or signs waits for a yes.
5. `engine.js` checks the target against the current picture and the worker sends the input.
6. After each finished sentence a second recognition corrects misheard words.

**One sharp picture per screen.** Three screens in one picture of 1440 pixels leave small text unreadable. So with the ChatGPT plan the planner can get every screen as a picture of its own (Preferences, "Picture of the screens"). `stills.py` in the worker takes them from the same capture before it is scaled down, and they go to `codex.py` without passing Chrome. The small video stays for motion and for the check of a target. `pictures.py` decides three things:

- **Size.** One picture pixel for each logical pixel on the screen in focus and two thirds on the others, never more than the screen has. Number, resolution and scale of the screens need no setting.
- **Focus.** The screen the user names, else the one Buddy works on or is about to work on, else the one with the pointer. The extension reports when it changes, only during a session. Without the extension it is the screen of the last input. If the planner needs another screen sharp, it answers `look N` and gets one more picture.
- **News.** A screen that shows the same as the picture the planner already has in this conversation is not sent again. A blinking text cursor is no news: one solid upright line, at most 3 logical pixels wide and at least 14 high. Everything else is, down to a single dot.

`sharp.py` keeps what each planner conversation has seen, writes positions with the number of the screen and turns the answer back into the coordinates of the small picture, so the checks and locks in `engine.js` are the same for both ways. A still picture carries the time of its video frame. `engine.js` therefore knows what the planner saw on each screen and follows a target from there, or from up to 300 ms before if that frame is too poor to follow. Then what it follows must look the same at the pointed place and where it is now. If the first still picture of a session fails, the session uses the small picture. The API route always does, because it would send and pay for every picture again with each request.

The application never sees sound or pictures. The key is only in the environment of the service, and the worker does not get it.

## Which model, and all the numbers

`PLANNERS` in `providers/__init__.py` lists the models and efforts for each way to the planner. `brain` turns the settings into one choice and falls back to the first entry for anything that is not listed.

The ChatGPT plan refuses `gpt-6.1-terra` and `gpt-6.2-sol` with a 429 for up to a minute after about five quick questions, in new conversations and new processes too. `codex.py` then gives the same question to the model in `SPARE` at once, stops Codex's own tries and goes back after `REST` seconds.

`tuning.py` is the table of all waits, limits and sizes. The app shows it under Preferences, Values. A knob for the adapter or the engine can be changed there and counts from the next session on. The others are read from the code that uses them. Each session writes the values and the model it used into its log.

## The question before a final step

Buddy does what the user asks to the end: it runs commands, sends, saves and publishes. Only three kinds of steps wait for a yes, given with the mouse or in words: deleting, buying and signing something binding. The planner flags them, but not all of them. So `eager.js` judges every step itself:

1. The planner has to copy the words on the control into `on`. `HARM` holds the words that delete, buy or sign. One of them on a short label holds the step back at once. Typed commands are judged by their text (`SHELL`). `caret` remembers what was typed since the last click, also after Tab or End, so Enter and Space are judged by what they submit.
2. A hint leads to a second look: a trash icon, a long label with such a word, or a label that says nothing, such as “OK”, after the user asked for something final. `closeup` in `engine.js` enlarges the spot and `LOOKER` in `providers/__init__.py` reads it. That conversation is not told what the plan is, because it would only agree with it. It takes about a second and most steps do not need it. Its answer is only used again while the picture of the spot stays the same.
3. If the second look cannot read the control, the click is refused. If the look fails, the step waits for a yes.
4. `answered` and `agreed` read the yes from the user's own words, not from the planner. It has to begin after the question, and every word of it has to belong to a yes: “yes, the first one” or “delete all of them?” is asked about again. It lapses with a new sentence.
5. `matches` compares the control with the question. The yes covers one step of the same kind, at the same place, on a label that says no more than the question did. “Delete all” needs its own yes, and so does Delete after Ctrl+A. Two final acts in one call are refused.
6. `deed` decides whether a question of the planner counts. “Shall I delete the note?” does. A question with “or”, with “not”, or about a name that only contains such a word does not.

Enter after typed text waits for the pause at the end of the sentence (`submits`), because half a sentence can be half a command. The text itself is typed at once.

Only the planner's own words tell the program what is on a control. A harmless label that was misread with full confidence is therefore not noticed.

## The end of a session

`engine.js` owns the end. `{"do":"extend","seconds":N}` moves it, and the event `limit` tells the app the time that is left. OpenAI closes a voice connection when its own limit is reached. `renew` in `eager.js` then opens a new one and keeps the conversation. This is tested against a simulated connection only.

## The session service

`python -m buddy.service OPTIONS` writes one event per line and reads one command per line. The module's docstring lists them. Any other client can use it the same way. `{"demo": true}` plays a scripted session.

## The floating window

`extension/` draws it, because only the Shell can keep something on top and place it on Wayland. `window.js` is the window, `orb.js` the ball that follows the voice, `extension.js` the connection to the app and the ripple. `ui/app.py` sends what to show as one JSON `Status` and owns all wording. `Buddy.message` and `Buddy.notice` in `ui/buddy.py` decide how long something is worth reading.

**The model never sees it.** The window reports the area it covers with `Cover` whenever it moves or changes size: the full size before it grows, and the old place for another 350 ms after it moved or shrank, because the video arrives a little late. `monitors.project` turns the area into one rectangle per shared monitor, and `engine.js` paints it grey in the picture itself, so the planner, the comparison of pictures and a recording get the same. The worker hears of every move at once, also while it takes a picture, greys out the same area in the sharp pictures, and what changes below it does not count as news. The pixels below are kept and come back at once when the window leaves. A click into the grey area is refused, and so is one at a place that was just uncovered, until the model has looked again. Only the current rectangle is lost, not the room it could grow into.

**It keeps clear of GNOME's messages.** They appear at the top centre too and take the keyboard when the pointer is there. While the window is shown they appear at the side.

**The keyboard belongs to the app Buddy types into.** The window takes it only for a click into its field or with Ctrl+Alt+Tab, never while an input of Buddy is running, and gives it back after sending, with Escape or after 25 seconds without a key. While it has the keyboard, `Typing` makes the service hold back new input. Buddy then plans again with the new words. Dragging asks for the pointer instead of grabbing it, because a grab would take the keyboard away too.

**It cannot answer itself.** Typed text and Yes or No go through the service, which refuses them while Buddy uses the pointer and keyboard and for a second after. The window then says so and puts the text back into the field.

The ripple at a click lasts 180 ms, because the engine waits until the screen rests before it looks again.

## Adding a spoken language

Add its hint to `SETTINGS` and its words for taking something back to `BACK` in `providers/__init__.py`, the stop and correction words to `speech.js`, the words that allow Enter to `SUBMIT`, the labels to `HARM`, `UNSURE` and `SYMBOL`, the answers to `YES` and `NO` and the questions to `QUESTION` in `providers/eager.js`, examples to `ui/window.py` and the choice to `language_row` in `ui/welcome.py`. Without these words the locks do not work in that language.

To translate the interface, copy `po/de.po`.
