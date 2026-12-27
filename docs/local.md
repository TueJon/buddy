# Local GNOME session

Running `buddy-terminal` without options from an interactive terminal starts a supervised local session. After terminal confirmation, the native GNOME mode shares the microphone and all active logical monitors and enables pointer and keyboard control. Use `buddy-terminal --all --debug` to explicitly start and record immediately in an interactive terminal. Use `buddy-terminal --pick` to select a subset through the system portal. Enable Allow Remote Interaction there. Check the monitor count in the terminal and speak after the live indicator appears. The session starts two seconds after the first screen has a picture, or at once when all have one. The terminal names a screen without a picture, and that screen joins by itself later. If no screen gives a picture within twelve seconds, the start ends with an error. Headless Chromium carries WebRTC audio and video. Only selected screens are captured. Keyboard input can affect a focused window on any display. Keep the intended window visible, close private material and avoid sensitive accounts. The model can misunderstand a request or follow malicious screen content. Its instructions are not a security boundary.

- `buddy-terminal --check` checks portal capabilities, the XKB layout and video pipeline construction without opening a stream.
- `buddy-terminal --seconds 120 --batches 32` adjusts the local session. By default the timer starts at session.started and runs for one hour, with no total batch limit. The terminal warns with 60 and 10 seconds remaining and sends a bell on timeout. Some terminals silence the bell. Use --seconds 0 to disable the local timer. Provider, network or display changes can still end a session. Each batch is limited to 12 gestures. Time limits are not dollar limits.
- Stop with Ctrl+C in the launching terminal, `buddy-terminal stop` from another terminal on the same desktop, or revoke access in GNOME. The spoken stop depends on cloud transcription and can arrive late. There is no system-wide Escape binding.

Install the checkout with `uv sync --extra guest`. Set OPENAI_API_KEY and BUDDY_CHROME to the provider credential and sandboxed Chromium executable respectively. Run `.venv/bin/buddy-terminal`. Selected monitors and audio are sent to the paid OpenAI Live service. With `--provider gemini` they go to Google instead, paid through GEMINI_API_KEY. That route is experimental, has shorter safety instructions and was tested with the real model only on drawn screens. The local worker uses system Python 3, PyGObject, GNOME's input-sources setting, libxkbcommon, the XDG desktop portal, PipeWire and GStreamer with VP8. Supported configuration here is GNOME Wayland, a single configured XKB layout and up to four selected monitors. Displays are enumerated again at startup. Restart after changing geometry or keyboard layout. Native mode ends on a monitor configuration change. It uses [Mutter's private session interface](https://raw.githubusercontent.com/GNOME/mutter/main/data/dbus-interfaces/org.gnome.Mutter.RemoteDesktop.xml), which can change across versions. Use --pick when unavailable.

Access lasts for this process only. It stores no restore token. By default it saves no audio or video to disk. The worker packs the screens into one video up to 1440 × 900. With multiple screens each has at most 720 pixels of width. For fine text use --picture sharp or use --pick and select just one. Screens are sorted left to right then by vertical position when positions are available, otherwise in portal order. The first pair occupies the top row and the next pair the bottom row. Pointer input is mapped to the matching stream in logical pixels. Empty areas are blocked before dispatch. A drag between two shared screens goes the straight way over the desktop, and where that leaves the shared screens, along the nearest one. So is pointer input on a screen that has no picture yet. While one is missing, typing is refused as well until a click has aimed at a visible target, and again once five seconds have passed since the last input. Two things the worker cannot notice: a click on something visible that raises a window on the missing screen, and a click of your own into a window there within those seconds. A drag that crosses the missing screen is refused like one that ends there. When the screen joins, input that was decided before its first picture is refused too. Gemini does not tell when an answer began, so its first pointer input on a screen that joined late is always refused once. Text is restricted to the supported character set and the current keyboard layout. Supported physical keys include volume up, volume down and mute. The desktop handles their step size. Audio control does not read the mixer state. Success of a dispatch does not verify the UI result.

## Early work and visual updates

The Live session requests high speech eagerness. A cue in the incremental German or English transcript can send an early hint to Live. The cue does not issue input. The model still decides whether and when to delegate. New debug traces log early.hint and the subsequent delegation and action timestamps.

Live receives the WebRTC track, while [Responses delegation](https://developers.openai.com/api/docs/guides/live-delegation) receives sampled frames. After a tool result, the client can also queue a recent frame from the same shared canvas before continuing. This can add billable image tokens. Large frames may be skipped to respect the data channel size limit. Look for feedback and feedback.skip in the trace.

## Acting while you speak

`buddy-terminal --provider eager` keeps GPT-Live as the voice and plans in the host. Every few words the newest transcript, the inputs already sent and the current screen go to GPT-6.1 Terra, which returns the next step or none. A hosted delegation only knows the words from before it started, so it cannot continue with what is said later. A plan that was requested before a correction is refused like any stale call. Text is typed clause by clause, also into terminals when asked. After typed text the host refuses Enter until the user said a word such as "Enter", "abschicken" or "such". The launcher, the address bar and find are exempt.

Measured on 2026-12-23 with one synthetic German request of 20.5 s on a drawn terminal, `python -m tests.eager_trial speech.wav eager|openai`:

| Route | Runs | Tab opened | Dictation typed |
|---|---|---|---|
| eager | 4 | 4.1 to 5.3 s after the start | first clause at 12 to 13 s, complete 3.3 to 3.8 s after the end |
| openai, already with priority | 1 | 22.6 s | not at all, typing into terminals is refused |

A correction in mid-sentence dropped the outdated text before it was typed and a spoken stop ended the session, two runs each. Not measured: a real desktop, a real voice with this route, rates. Both OpenAI routes now use the priority tier at twice the token price. In a replay of eleven transcript prefixes the median answer took 0.93 s instead of 6.0 s.

### Start menu, planner and listener

`buddy-terminal` without options opens a menu. Enter starts with the last choice, the next entry with the recommended settings. The choice is stored in `~/.config/buddy/last.json`. The same choices exist as options: `--provider silent|eager|gemini|openai`, `--planner api|codex`, `--listener check|api|codex|off`.

`codex` sends these calls through the ChatGPT plan of the signed-in Codex CLI (`codex app-server`, experimental) instead of the API. Voice or recognition always need the API key. Measured on 2026-12-23 with a scripted transcript, one session at a time:

| | API | Codex plan |
|---|---|---|
| Planner, GPT-6.1 Terra, priority | about 1.0 to 1.3 s | median 1.1 to 1.5 s, p90 1.8 to 2.4 s |
| Listener, GPT-6.3 Astra | mostly 1.3 to 1.9 s | 1.8 to 8.0 s |

By default `gpt-transcribe` recognizes each finished utterance once more as a whole (`check`). In 112 utterances of real sessions the median answer took 0.48 s, for $0.0045 per minute. Astra would have led to a clearly better decision in 8 of them and a worse one in 2 or 3. `gpt-transcribe` got about 6 of the 8 right, before Astra usually answers. Astra remains a choice.

`--picture sharp` with `--planner codex` gives the planner one sharp picture per screen instead of the small picture of all. A screen that did not change is not sent again. `--picture overview` is the small one. How it works is in [architecture.md](architecture.md).

GPT-6.2 Sol on the ultrafast tier answered in 1.1 s but was throttled (HTTP 429) within seconds. A turn carries 10,000 to 25,000 tokens, mostly cached. About two minutes of trials did not move the weekly plan usage by a full percent. The terminal shows the usage before and after a session.

### Without a voice

`buddy-terminal --provider silent` uses the same planner and listener but no speaking model. `gpt-live-transcribe` streams the words, answers and questions appear as one line in the terminal and a desktop bubble. The screen goes to the planner only. Nothing is spoken, so nothing can talk over the user or come back through the microphone. On one minute of a real session the first word arrived 0.5 to 1.2 s after it began and the last one mostly 0.3 to 0.6 s after the end. Recognition costs $0.017 per minute instead of about $0.07 for the voice. `BUDDY_KEYWORDS=Grafana,Nextcloud` adds names it should know. A lost connection is opened again and the sound of the gap follows.

### What the first real sessions changed

- **Going in circles.** The planner opened the wrong browser window again and again. Each step now keeps what was seen and aimed at, and an input sent twice without new words is refused. On recorded screens of that session the right tab was found in 5 of 5 runs, before in 2 of 5.
- **Correcting text.** Select-all does nothing in a terminal. The planner states the text that shall stand there (`rewrite`), the host erases and types the difference, only in text it typed itself.
- **Sending.** A step the planner marks as reaching other people is held back until the user has spoken again after a question that names recipient and text. With a drawn chat it asked first in 8 of 8 answers and sent after a yes in 4 of 4. Since then the host also judges the words on the control and reads the yes itself, see [the question before a final step](architecture.md#the-question-before-a-final-step). Since 26 December 2026 sending needs no yes any more: in two real sessions the lock on Enter had blocked clear orders again and again.
- **Timing.** Two plans may overlap while the user speaks, an outdated question or report is not spoken, the voice is told about each input, the connection stays open and an outage of up to 20 s does not end the call. This roughly doubles the planner calls during speech.
- **Hearing.** The planner only reads the transcript. "Nein, vergiss" was once transcribed as "einfach, wie es", and it kept typing. GPT-6.3 Astra now listens to the sound of each utterance in parallel. It corrects misheard words for the planner and halts pending input when the user takes something back that the transcript missed. It answered 1.7 to 2.2 s after the last word in most cases, 3.8 s at worst, so it cannot prevent a quick click. In twelve clips from real sessions it understood every passage the transcript had wrong.

## Test boundaries

`python -m unittest discover` checks the controller, interruption, timing and gestures. `tests/test_portal.py` checks the capture pipeline and the sharp pictures, `tests/test_desktop.py` how the monitors are recorded and pointed at. Both skip themselves without GStreamer, so run them with the system Python as well. `node tests/eager_rules.js` and `node tests/call_rules.js` check the planner's route and the hosted call with a scripted model. `python -m unittest tests.consent_checks` checks that nothing starts when the user cancels before or during the consent step. For a paid synthetic transport test run `python -m tests.local_synthetic /path/to/padded-blue-command.wav` from the checkout with Playwright, system Cairo and GStreamer. The fixture uses a drawn monitor, fake audio device and intercepted input. The first 8 seconds of the WAV should be silent. Ask to click the blue circle. This test does not cover the real portal grant, hardware microphone, physical key delivery or speaker playback.

## Local debugging

Run `buddy-terminal --debug --seconds 120` in a terminal and confirm the warning.
Share only displays relevant to the failure. Close private windows and
notifications first. Stop with Ctrl+C or `buddy-terminal stop`. Debugging adds
encoding and disk work, which can affect timing. Normal live service billing
and transmission still apply. The trace has no separate upload.

The terminal prints the session directory under
`$XDG_STATE_HOME/buddy/debug` (default `~/.local/state/buddy/debug`).
It is owner-only, unencrypted, and retained until you delete it. The recordings
can include bystanders, credentials visible on screen, and dictated text.
Never commit them. Debug mode does not install a global keylogger.

- Start with `timeline.txt` for spoken transcripts, requests, dispatches,
  results, stop reason and summary.
- `microphone.webm` captures the browser microphone track including its processing.
  `screen.webm` captures the shared canvas before WebRTC transmission.
  `reply.webm` captures the incoming model audio track if one arrived.
- `events.jsonl` contains relative milliseconds, recording start offsets, media
  chunks, model settings, transcript deltas, tool calls, accepted portal input
  events, frame counts per monitor and available usage and errors. Sort by
  `ms` across asynchronous sources. Subtract each recording's start time to
  locate a corresponding point in its media file. Timing is approximate.

The video shows the sender's view. It cannot prove which frames arrived at
the model. Compare tool requests with the normalized dispatch, then the
portal coordinates and the next visible screen change. A successful input
alone does not establish completion. Internal model reasoning is unavailable.
Abrupt termination can lose the final chunk and summary. Earlier sessions
without the flag cannot be reconstructed.

## Microphone signal check

Run `buddy-terminal --mic-check` for local level readings and
available browser input names. It does not open a desktop stream, store audio
or start a paid session. Choose one device with a unique, case-insensitive
substring, for example `buddy-terminal --all --debug --mic USB`. Omitting
`--mic` uses the browser default. Device selection is local to this process.

Speak briefly during the level check and wait for Live before the actual
request. The check rejects a silent stream before desktop access or billing.
It detects signal, which can include background noise. It cannot verify
speech recognition. Debug traces include the selected track label, peak
level in dBFS and outgoing audio bytes. If the track falls silent during
a call, the terminal warns after eight seconds. Check mute and routing or
select another microphone. The check never switches to a different device
without an explicit selection.

If the first 2.5 seconds of Chrome capture contain too little signal,
the check tries a direct Linux source for another six seconds when
`pactl` and `parec` are installed. Keep speaking during this check.
The fallback uses the named input or the system default, excludes monitor
sources and skips ambiguous matches. It does not change the default input.
It sends PCM to the existing WebRTC path and has no browser echo cancellation.
Use headphones if playback leaks into the microphone. The debug timeline
identifies which input path was used. If both are silent, compare a second
physical microphone with `--mic-check --mic NAME` before starting a call.

## Interruptions and pointer checks

Recognized explicit stop phrases such as “Stopp”, “hör auf” and “vergiss das”
end the **whole session**. Relaunch to continue. Spoken stop detection depends
on incoming transcript fragments. Use Ctrl+C or `buddy-terminal stop` if
recognition is slow. An already delivered click cannot be undone. Releases of
held keys and mouse buttons are permitted during cancellation.

Recognized corrections interrupt pending gestures. Old delegation IDs are
retired and subsequent input requires a new request and a fresh delegation.
With missing IDs, or if a new instruction is not recognized, restart the
session. Speech matching can miss variants or trigger on quoted text.

For a pointer target, compare its monitor with the most recent explicit
feedback frame when available. A large visual change blocks the batch and
requests re-evaluation. Multiple pointer targets in one batch and clicks
immediately after Escape also require a fresh view. This heuristic can block
legitimate clicks on animated content and cannot detect every small change
or an incorrectly chosen target. Debug traces include target.check events
and delegation IDs. A third monitor is the bottom-left video tile.
