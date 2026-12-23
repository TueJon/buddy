# Guide

[A session](#a-session) · [The floating window](#the-floating-window) · [Speaking well](#speaking-well-to-buddy) · [Settings](#settings) · [Games](#games) · [When something goes wrong](#when-something-goes-wrong)

## A session

Press <kbd>Super</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd>, or **Start** in the app. The edge of the screen glows while Buddy has the pointer and keyboard, and every click leaves a ripple. End the session with the same shortcut, with the red button or by saying “Stop”.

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
- **Say Enter when you want it.** Buddy types without sending. “Press enter”, “send it” or “search” allow it. Only the app launcher, the address bar and the search of a page need no such word.
- **Teach it names.** Add people, projects and products under Preferences, Account, Vocabulary.

## Settings

| Setting | What it changes |
|---|---|
| Answers | Text, or a voice for about $0.05 more per minute |
| Screens | All of them, or GNOME asks which. Fewer screens make small text readable. |
| End after | 30 minutes, from 5 minutes to no limit |
| Use the whole keyboard | Off limits Buddy to a short list of keys |
| Floating window | On or off, whether it grows for messages, and the glow |
| Decides clicks and text | Your ChatGPT plan or the API |
| Second listen | Checks every sentence again for misheard words |
| Keep a history | Words and actions of the last 200 sessions |

**Models and Providers** in the menu shows which model does what and who pays for it. The same list is on the account page:

<img width="560" src="images/account.webp" alt="The account page with the models in use">

## Games

“Walk forward for two seconds”, “look to the right”, “press F”. Buddy holds keys for up to five seconds at a time and turns the view with the mouse. Every step takes a second or two to plan, so it can walk somewhere or open a menu, but not fight.

- Share only the screen with the game. The whole keyboard has to be allowed in Preferences.
- “Stop” lets go of every key at once, as do the red button and the end of a session. Voice is the surest way, because a game can keep the mouse pointer to itself, and the shortcut may not work while Buddy holds Shift, Ctrl or Alt.
- After a single letter or a held key, <kbd>Enter</kbd> needs your word for it, as after typed text.
- Play offline. The rules of an online game may forbid automated input.

## When something goes wrong

| What you see | What helps |
|---|---|
| No floating window | Log out and in once after installing. Then check that it is on in Preferences. The app window shows the session as well. |
| “No sound from the microphone” | Choose another microphone in Preferences and check that it is not muted in GNOME. |
| “A browser component is missing” | Install Google Chrome. |
| “OpenAI does not accept the key” | Enter it again in Preferences, Account. |
| “The limit of your OpenAI account is reached” | Raise it at platform.openai.com or wait a moment. |
| “The ChatGPT plan does not answer” | Run `codex login` in a terminal, or choose the OpenAI API in Preferences. |
| “More than one keyboard layout is set” | Keep a single layout in the GNOME settings, otherwise typed text comes out wrong. |
| It clicks beside the target or misreads text | Share only the screen you work on. |

### Look behind a session

<img align="right" width="44%" src="images/history.webp" alt="A session in the history with words, steps and answers">

**History** lists what you said and what Buddy did.

**Debug mode** under Preferences, Privacy, saves the sound, the video and every picture and text sent to the planner and the check, with their answers. After the session it opens as a page on which you can jump to every moment. The files are large, are not encrypted, show everything that was on your screen, passwords included, and stay until you delete them. It is off by default.

Please never attach such a recording to an issue.

<br clear="right">
