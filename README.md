<div align="center">

<img src="docs/images/hero.webp" alt="Buddy: speak, and your desktop does it. Buddy asks before it sends a message to Anna.">

![Ubuntu 26.04](https://img.shields.io/badge/Ubuntu-26.04-E95420?style=flat-square) ![GNOME 50 on Wayland](https://img.shields.io/badge/GNOME%2050-Wayland-4A86CF?style=flat-square) [![License: MIT](https://img.shields.io/badge/license-MIT-3f6bff?style=flat-square)](LICENSE)

**[Install](#install)** · **[Guide](docs/guide.md)** · **[Costs](#what-it-costs)** · **[Privacy](docs/privacy.md)** · **[How it works](docs/architecture.md)**

</div>

# Buddy

**Say what you need. Buddy sees your screen, clicks and types for you, and starts while you are still talking.**

No commands to learn and no plugins for single apps. Buddy looks at the screen like you do, so it works in the browser, the terminal, a chat or your files.

<div align="center">

<img src="docs/images/demo.webp" alt="Someone asks for oat milk on the shopping list, corrects it to two cartons and has a message written to Anna. Buddy asks before it sends the message.">

<sub>A scripted demo with invented apps and people. The clicks, the typing and the floating window are real.</sub>

</div>

## Why Buddy

<table>
<tr>
<td width="50%"><img src="docs/images/correct.webp" alt="The steps of a session. One of them is marked as corrected."></td>
<td width="50%"><img src="docs/images/ask.webp" alt="The question: Send “Shall we meet at the Lower Belvedere at two?” to Anna? With No and Yes."></td>
</tr>
<tr>
<td valign="top"><b>Change your mind in mid-sentence</b><br>“No wait, the other one.” Buddy drops what it planned and takes the new course. You can unfold every step it took.</td>
<td valign="top"><b>It asks before it matters</b><br>Buddy does what you ask, sending and saving included. Before it deletes, buys or signs something it stops and asks. It can miss one, so <a href="#please-keep-an-eye-on-it">keep an eye on it</a>.</td>
</tr>
<tr>
<td><img src="docs/images/answer.webp" alt="The floating window with an answer about opening hours."></td>
<td><img src="docs/images/held.webp" alt="A warning: Held back, the screen changed in the meantime."></td>
</tr>
<tr>
<td valign="top"><b>Small until there is something to read</b><br>The floating window shows what Buddy hears and does. It grows for answers, moves where you want it and takes typed text too.</td>
<td valign="top"><b>It looks twice</b><br>If the target changed after Buddy looked, the click is held back and Buddy looks again.</td>
</tr>
</table>

- **The whole keyboard.** Shortcuts, Print, copy and paste. A switch limits it to a short list, and locking the screen is always refused.
- **German and English**, for your voice and for the app.
- **A native app.** GTK 4, light and dark, your accent colour, the key in the GNOME keyring.
- **Traceable.** A history of every session, and a debug mode that shows what each model got and answered.

## Install

You need **Ubuntu 26.04** with GNOME on Wayland, **[Google Chrome](https://www.google.com/chrome/)**, which Buddy uses invisibly for sound and picture, and an **[OpenAI API key](https://platform.openai.com/api-keys)**.

Clone this repository, then in its folder:

```bash
./packaging/build-deb.sh
sudo apt install ./dist/buddy_1.0.0_all.deb
```

1. Open **Buddy** and follow the introduction.
2. Log out and in once, so that GNOME loads the floating window.
3. Press <kbd>Super</kbd> + <kbd>Alt</kbd> + <kbd>Space</kbd> and speak.

**Just curious?** `buddy --demo` plays a scripted session. It needs no key and controls nothing.

<details>
<summary>Install for your user only, without root</summary>

```bash
./install.sh            # install or update
./install.sh --remove   # remove it, keeps settings and history
```

The app then runs from this folder, so keep it.
</details>

## Say it like this

<img align="right" width="46%" src="docs/images/app.webp" alt="The app window with the start button, the shortcut and examples of what to say">

> “Open the browser and find a table for two tonight.”

> “Put the browser on the left and the notes on the right.”

> “Take a screenshot of this chart and paste it into the report.”

> “Write Anna that I am ten minutes late.”

> “Go to the terminal and dictate a prompt for the agent.”

“Stop” ends the session, and so does the shortcut. Buddy finishes what you ask: it runs the command you dictate and sends the message, once you have paused. Say “only type it” when you want to send it yourself.

The **[guide](docs/guide.md)** shows the rest.

<br clear="right">

## What it costs

Buddy is free. You pay OpenAI directly. These are estimates from our own sessions:

| | per minute |
|---|---|
| Speech recognition, always | about $0.02 |
| Planning with your ChatGPT plan, through [Codex](https://github.com/openai/codex) | nothing extra, uses your quota |
| Planning through the API instead | about $0.30 |
| Answers with a voice instead of text | about $0.05 more |

A session ends after 30 minutes unless you change that. The time limit is not a spending limit, so set one at OpenAI too.

<details>
<summary>About the ChatGPT plan</summary>

Buddy uses the Codex command on your computer and the ChatGPT account you signed in to there. OpenAI's terms for that account apply. A move to [Sign in with ChatGPT](https://developers.openai.com/siwc/token-sharing-open-source), which OpenAI offers for open-source apps, is planned. Without a plan, or if you prefer it, the API key does the planning.
</details>

## Privacy

- **During a session** your microphone and the shared screens go to OpenAI. There is no server of ours, no telemetry and no account.
- **Outside a session** no sound or picture is recorded or sent.
- **On your computer** stays a history of your words and its actions. You can switch it off. Sound and video are saved only in debug mode.

[All details](docs/privacy.md), with what is stored where.

## Please keep an eye on it

Buddy can misunderstand you, and text on the screen can mislead it. Its rules reduce that risk and do not remove it. The program itself checks what stands on a button before it deletes, buys or signs, but it learns the words on the button from the model, which can misread them. Watch it, close private windows, and do not leave it alone with accounts that matter.

What it does not do well yet:

- GNOME 50 on Wayland only, with one to four screens and a single keyboard layout.
- Small text is hard to read for it on several large screens. Share fewer of them.
- It was tested by one person on a few machines so far. There is no measured success rate for everyday use.

## Contribute

Bug reports, translations and tests on other hardware help most. Start with [Contributing](CONTRIBUTING.md) and [How it works](docs/architecture.md). Report security problems [in private](SECURITY.md).

<sub>MIT licensed. The package contains [Playwright](https://github.com/microsoft/playwright-python) (Apache 2.0). Buddy is not affiliated with OpenAI, Google, Canonical or the GNOME Foundation.</sub>
