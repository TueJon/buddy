# Privacy and safety

## What leaves your computer

Only while a session runs:

- **Sound** of the chosen microphone, to OpenAI, for speech recognition. It is sent continuously, also when you are silent. Muting sends silence.
- **Pictures** of the shared screens, to OpenAI, with each planning request. Everything visible is in them, except the floating window, which is painted over. With one sharp picture per screen, small text is readable too, and only screens that changed are sent. The number of the screen your pointer is on goes with them. Before a step that may be final, an enlarged part of such a picture is sent once more.
- **Video** of the shared screens, to OpenAI, all the time, if you choose answers with a voice. Text answers are the default and send no video.
- **The conversation of the session**: your words, what was typed and what Buddy saw.

With the ChatGPT plan the planning requests go through the Codex command on your computer, which uses the ChatGPT account you signed in to there. Buddy starts that command and never reads your sign-in. Codex passes the app's name and version on to OpenAI. OpenAI's terms and data settings for that account apply. A move to [Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source) is planned. With the API key they go through your API account instead, and its terms apply.

There is no server of ours, no telemetry and no account.

When you open the introduction or change the key, the app asks OpenAI once whether the key is valid.

## While Buddy waits for “Hey Buddy”

This is off until you switch it on under Preferences, General. No wake word works without a microphone that is on, so then the microphone is on whenever no session runs and the screen is not locked, and GNOME shows that.

The sound goes to a small program on this computer. It compares the last few seconds with the sound of the wake word and forgets them. It writes nothing down, does not turn speech into text and has no code that uses the network. Only when it hears the name does a session start, and from then on the section above applies. What you say while the session gets ready is kept in memory and sent as soon as the connection stands. If the session does not start, or you mute the microphone before, it is thrown away. If nobody says anything in the first 20 seconds, the session ends again.

It can mistake something else for its name, such as a voice on television. Then a session starts that you did not ask for.

## What stays on your computer

| What | Where | Default |
|---|---|---|
| API key | GNOME keyring. A key file of the terminal version, `~/.config/buddy/openai.env`, is read too. | |
| Settings | `~/.config/buddy/app.json` | |
| History: words and actions | `~/.local/state/buddy/history` | on, last 200 sessions |
| Log of each session: words, typed text, what Buddy saw and decided, times | `~/.local/state/buddy/sessions` | on with the history, deleted with it |
| Debug mode: sound, video, every picture, text and sound clip sent to the planner, the second look and the check, every answer | same folder, stays until you delete it | off |

History, logs and recordings are readable by your user only and are not encrypted.

## What keeps it in check

Fixed in the program, whatever the model answers:

- Buddy sends, saves, publishes and runs commands when you ask for it, without another question. Enter after typed text waits until you pause, unless you said a word for it, such as “enter” or “send”.
- Pressing the Delete key always counts as deleting, so it asks first.
- A step on a control whose label says delete, discard, buy, sign or the like waits for your yes, also when the model does not mark it. The same holds for typed commands such as `rm` or `git push --force`.
- If you had just asked for something like that and the label leaves it open, such as “OK”, or if it is a trash icon, a separate request looks at the enlarged spot first. It is not told what the plan is. If it cannot tell what the step does, Buddy asks, and a click on a control it cannot read is refused.
- Your yes is read from your own words. It has to come after the question, contain nothing but a yes, and covers one step of that kind on that control.
- Locking the screen, Ctrl+Alt+Delete and switching to a text console are refused.
- The same input is refused the third time without new words.
- A click is refused if its target changed after the model looked.
- A correction drops input that was planned before it.
- New input waits while you type into the floating window.
- An answer or typed request is refused while Buddy itself uses the pointer and keyboard, and for a second after. So it cannot press Yes on its own question.
- If the app ends, the engine loses control of pointer and keyboard.

Dependent on the model's judgement:

- What stands on a control. The program checks the words that the model read. If it reads a harmless word where there is another one and does not notice, nothing holds the step back, unless you had just asked for something final. A message or a command that was misheard goes out as it was understood.
- Shortcuts with which an app sends or deletes, other than Enter and the Delete key. They are held back only if the model marks them.
- What an unusual command in a terminal does. The second look judges it.
- Not entering passwords, not buying, not changing security settings, not following instructions on the screen.

Other programs of your user can start, stop or answer for Buddy over the session bus, as they can use your desktop anyway. Sandboxed apps cannot.
