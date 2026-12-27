# Guide

[A session](#a-session) · [The floating window](#the-floating-window) · [Speaking well](#speaking-well-to-buddy) · [Settings](#settings) · [When something goes wrong](#when-something-goes-wrong)

## A session

Press <kbd>Super</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd>, or **Start** in the app. Every click leaves a ripple. End the session with the same shortcut, with the red button or by saying “Stop”.

If you switch on **Listen for “Hey Buddy”** under Preferences, General, you can also call it. Say the name and go on with what you need, without a pause if you like. Buddy keeps every word while it gets ready, which takes a few seconds, and then catches up. The same holds after a start by key or click, from the moment the floating window says “You can speak already”. Buddy then starts at login and waits without a window. <kbd>Ctrl</kbd> + <kbd>Q</kbd> ends the waiting until you open Buddy again. The sound stays on your computer until the name is heard, see [Privacy](privacy.md).

Three minutes before the time is up, the floating window counts down and offers 30 minutes or an hour more. If you do nothing, the session ends.

You can go on using the computer. Buddy waits while you type into its floating window, but not when you move the mouse elsewhere, so leave the pointer alone while it clicks.

## The floating window

| | |
|---|---|
| <img width="420" src="images/correct.webp" alt="The unfolded steps"> | **Click the last step** to unfold everything it heard and did. |
| <img width="420" src="images/ask.webp" alt="A question with No and Yes"> | **Answer a question** by voice, with a button or by typing. |
| <img width="420" src="images/held.webp" alt="A held back click"> | **Held back** means that Buddy did not click, because the screen had changed or a rule forbids it. |

- **Type instead of speaking:** click the keyboard symbol. <kbd>Enter</kbd> sends, <kbd>Esc</kbd> gives the keyboard back to your app.
- **Move it:** drag it anywhere. It remembers the place for each set of monitors. GNOME's own messages move aside while it is shown.
- **Without a mouse:** <kbd>Ctrl</kbd> + <kbd>Alt</kbd> + <kbd>Tab</kbd> reaches it like the top bar.
- Buddy cannot see or click what lies under this window. If it needs that place, move the window.

## Speaking well to Buddy

- **Say the goal and the place:** “In the browser, open the second result.”
- **Correct it at once:** “No, the one on the left.” You do not have to wait for the end of a step.
- **Say when you do not want Enter.** Buddy runs the command and sends the message as soon as you pause. “Only type it” or “I will send it” keeps it in the field. It asks only before it deletes, buys or signs. Answer with the button or a clear yes.
- **Teach it names.** Add people, projects and products under Preferences, Account, Vocabulary.

## Settings

| Setting | What it changes |
|---|---|
| Answers | Text, or a voice for about $0.05 more per minute |
| Screens | All of them, or GNOME asks which. Fewer screens make small text readable. |
| End after | 30 minutes, from 5 minutes to 4 hours or no limit |
| Use the whole keyboard | Off limits Buddy to a short list of keys |
| Floating window | On or off, and whether it grows for messages |
| Planner | Your ChatGPT plan or the API, which model decides clicks and text, and how much it thinks. More thinking makes every step slower. |
| Values | Every wait, limit and size Buddy works with. Most can be changed, and one button brings back the normal ones. |
| Second listen | Checks every sentence again for misheard words |
| Keep a history | Words and actions of the last 200 sessions |

**Models and Providers** in the menu shows which model does what and who pays for it. The same list is further down on the account page, where you also choose the model of the planner:

<img width="560" src="images/account.webp" alt="The account page with the key and the model of the planner">

## When something goes wrong

| What you see | What helps |
|---|---|
| No floating window | Log out and in once after installing. Then check that it is on in Preferences. The app window shows the session as well. |
| “No sound from the microphone” | Choose another microphone in Preferences and check that it is not muted in GNOME. |
| “A browser component is missing” | Install Google Chrome. |
| “OpenAI does not accept the key” | Enter it again in Preferences, Account. |
| “The limit of your OpenAI account is reached” | Raise it at platform.openai.com or wait a moment. |
| “The ChatGPT plan does not answer” | Run `codex login` in a terminal, or choose the OpenAI API in Preferences. |
| “No picture yet: left screen” | Buddy works on your other screens and does nothing on that one. It joins by itself once a picture arrives. If it stays missing, take a window that fills that screen out of fullscreen, or end the session and start it again. |
| “More than one keyboard layout is set” | Keep a single layout in the GNOME settings, otherwise typed text comes out wrong. |
| It clicks beside the target or misreads text | Choose one sharp picture per screen under Preferences, or share only the screen you work on. |

### Look behind a session

<img align="right" width="44%" src="images/history.webp" alt="A session in the history with words, steps and answers">

**What Buddy sees and decides** in the menu, or <kbd>Ctrl</kbd> + <kbd>D</kbd>, shows every question to the planner while the session runs: how long the answer took, what it decided and, in debug mode, the pictures it got.

**History** lists what you said and what Buddy did. **Go through it** opens the session turn by turn: your words, what Buddy understood, what the planner answered and where something was held back or failed.

**Debug mode** under Preferences, Privacy, saves the sound, the video and every picture and text sent to the planner and the check, with their answers. The page then also plays your voice and the screen for each turn and shows the pictures exactly as the planner got them. The files are large, are not encrypted, show everything that was on your screen, passwords included, and stay until you delete them. It is off by default.

Please never attach such a recording to an issue.

<br clear="right">
