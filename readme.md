<img src="config/hexvert.png" alt="Hexvert logo" width="128">

# Hexvert

A voice assistant for your computer. It hears you, sees your screen when you ask, answers out loud, and does things for you: opens apps, changes settings, keeps your to-do list, finds things in your documents. It runs on Windows, macOS and Linux with your own free Gemini API key. There is no Hexvert account and no subscription.

If you used an earlier version, your settings, keys, memory and history move over by themselves the first time Hexvert starts, and the old folders stay where they are.

![The eight Hexvert units](docs/hexvert-units.png)

---

## 🚀 Capabilities

### New in 1.2
| Feature | What you get |
|---|---|
| 💬 Chat view | Your messages and Hexvert's answers in readable bubbles, with copy buttons, instead of a terminal log |
| 🕑 Past conversations | **Ctrl+H** to search everything you talked about, and export it |
| ❔ Help and search | **F1** for examples and shortcuts, **Ctrl+K** to find any action, setting, skill or routine |
| ⚙️ Clearer settings | Five groups and a search box |
| 👁️ Eight units | Hexvert, Prism, Kiln, Quill, Dart, Tempo, Anvil and Loom: each has its own eye, voice, way of working and tools at hand. The right one takes over by itself: ask for code and Kiln comes, ask about homework and it is Quill |
| ✅ To-do list | *"Add buy milk to my list, remind me at 6"*. Hexvert reminds you when it is due |
| 🗓️ Calendar and notes | Hexvert's own calendar on your computer, and daily notes in any Markdown or Obsidian folder |
| 🔎 Document search | *"Find where my notes talk about entropy"*, in the folders you choose |
| 🏠 Smart home | Lights, plugs, fans and scenes through your own Home Assistant |
| 🔔 Missed notifications | *"What did I miss?"* (Linux, off until you switch it on) |
| 🧩 Several steps, one yes | *"Sort my downloads, then open the folder"*: Hexvert shows the plan, asks once, and checks every step |
| 📦 Sorting folders | Files go where they belong. Nothing is overwritten, and *"undo that"* puts everything back |
| ☀️ Good morning | Weather, calendar, tasks, bills that are due and headlines in a few sentences |
| 🔑 Where did I put it? | *"My passport is in the blue drawer"*, and months later *"where is my passport?"* |
| 💸 Spending and bills | *"I spent 200 on lunch"*, *"how much this week?"*, and a reminder before a bill is due or a warranty ends |
| ✍️ Marked text | Mark text in any program: *"make this polite"*, *"translate this"*, *"explain this"* |
| 🎓 Studying | Flashcards from a PDF, a short quiz every day, and notes of a class or meeting |
| 🩺 Slow computer? | *"Why is my laptop slow?"* finds the cause and says what helps |
| ▶️ Routines | *"Start study mode"*: one phrase opens apps, starts a timer and silences notifications |
| ✋ Interrupt by talking | Talk over Hexvert and it stops to listen. Optional, for headphones |
| 🛡️ Risky steps wait for you | Code, restarting and other risky actions run only after you click. Messages go out as soon as you ask for them |

### Talking
- **By voice**, in any language, through Gemini Live. Hexvert keeps the language you speak. If the connection drops, or you switch to another unit, voice or microphone, the conversation goes on. Type *"new conversation"* to start over.
- **By typing**, with files and screenshots, at any time.
- **Hold to talk:** hold **Ctrl+Space** and the microphone is only open while you do. On Windows this works in every window, elsewhere in Hexvert's own.
- **A wake phrase**, recognised on your computer: *"Hey Hexvert"*. Until Hexvert hears it, no sound leaves the computer, and after two quiet minutes Hexvert sleeps again.
- **Other voices:** Piper or your system's own voice without the internet, or ElevenLabs and Fish Audio with your own key.
- Hexvert recognises its own voice from the speakers and does not answer itself.

### Doing things
| Ask for | Examples |
|---|---|
| Apps and windows | *"Open Spotify"*, *"put the browser on the left"* |
| The computer | volume, brightness, Wi-Fi, dark mode, lock, shut down |
| What is on the screen or in front of the camera | *"What does this error mean?"* |
| The web | news, prices, comparisons, research, weather, flights |
| A browser | opening pages, reading them, filling things in |
| Files | finding by name, age or what they are about, moving, renaming, sorting, summing up, converting |
| Documents | writing and changing Word, PowerPoint and Excel files |
| Code | writing, explaining, repairing and running it, or a small project |
| Media | YouTube, and whatever is playing |
| Messages | WhatsApp, Telegram, Discord |
| Games | Steam and Epic updates |
| Time | reminders that also come when Hexvert is closed and can repeat, tasks, calendar |

You can take back many of these with *"undo that"*: files that were moved, renamed, created or written, and changed settings.

### Knowing its way around
- **A built-in handbook:** Hexvert's own settings, shortcuts of common programs, fixes for common computer problems and terminal commands, all without the internet. Your own `.md` files in `~/.config/hexvert/handbook/` (Linux) are read too.
- **Several steps in one request:** if a step fails, Hexvert tries another way and says what did not work.
- **Free keys last longer:** when Google's limit for one voice model is reached, Hexvert goes on with the next one.

### Knowing you
- **Memory:** what you tell Hexvert about yourself stays on your computer. The memory page in Settings shows every fact and deletes any of them.
- **Watching for you:** headlines about topics you name, and warnings when the computer runs hot or full.
- **Your own look:** name, voice and colour, all without a restart.
- **Add-ons:** one Python file in `plugins/` teaches Hexvert something new. `plugins/_template.py` shows how.

---

## ⚡ Quick Start & How to Run

### Linux Release (Standalone Binary — Recommended)
1. **Install system packages** (for audio, media control, typing/window automation, and Qt6):
   - **Arch / EndeavourOS**:
     ```bash
     sudo pacman -S portaudio playerctl ydotool xdotool qt6-base
     ```
   - **Debian / Ubuntu**:
     ```bash
     sudo apt update && sudo apt install portaudio19-dev playerctl ydotool xdotool libxcb-cursor0 libgl1
     ```
   - **Fedora**:
     ```bash
     sudo dnf install portaudio playerctl ydotool xdotool qt6-qtbase
     ```
2. **Download & extract** the release archive:
   ```bash
   sha256sum -c SHA256SUMS.txt
   tar -xf hexvert-linux-x86_64.tar.xz
   cd hexvert-linux-x86_64
   ./install.sh
   ```
   `install.sh` installs the standalone bundle to `~/.local/lib/hexvert/`, links `~/.local/bin/hexvert`, and creates a `Hexvert.desktop` launcher in `~/.local/share/applications/`.
3. **First launch & API key setup**:
   - Launch **Hexvert** from your application menu or run `hexvert` in a terminal.
   - On first launch, enter your free Gemini API key from [Google AI Studio](https://aistudio.google.com/app/apikey) in the setup screen (or set `GEMINI_API_KEY` in `~/.config/hexvert/.env`).
   - Settings, keys and long-term memory are in `~/.config/hexvert/`; chats, tasks and notes are in `~/.local/share/hexvert/`.

### Method 1: Automatic 1-Click Launch (Recommended for Windows)
1. Clone the repository:
   ```bash
   git clone https://github.com/helperxpl-prog/hexvert.git
   cd hexvert
   ```
2. Double-click **`run.bat`**.
   - It will automatically set up the virtual environment, install requirements, and launch Hexvert.
3. On first launch, enter your free Gemini API key from [Google AI Studio](https://aistudio.google.com/app/apikey) and click **START Hexvert**.

---

### Method 2: Manual Setup (Windows, macOS, Linux)
```bash
# 1. Clone repository
git clone https://github.com/helperxpl-prog/hexvert.git
cd hexvert

# 2. Create and activate virtual environment
python -m venv .venv
# On Windows:
.\.venv\Scripts\activate
# On macOS / Linux:
source .venv/bin/activate

# 3. Install OS-tailored dependencies
python setup.py

# 4. Start Hexvert
python main.py
```

---

## 🎙️ How to Use & Voice Commands Reference

You can talk to Hexvert naturally in **any language** (English, Hindi, Urdu, Kashmiri, etc.) or type in the bottom command input.

### 🌟 Example Voice Commands

| Category | Example Voice Prompt | What It Does |
|---|---|---|
| **👀 Vision & Screen** | *"Look at my screen and summarize what's open"* | Captures current desktop screen and analyzes it |
| **📷 Webcam Vision** | *"Open camera and tell me what you see"* | Captures webcam snapshot and describes items |
| **🚀 App Launcher** | *"Open Spotify / VS Code / Chrome"* | Launches native apps and programs |
| **🎵 YouTube & Media** | *"Play interstellar soundtrack on YouTube"* | Searches and starts video playback directly |
| **🔍 Live Search & News** | *"What are the latest tech headlines today?"* | Fetches grounded live Google search & news |
| **💻 Code Helper** | *"Review this Python function and find bugs"* | Analyzes, explains, or generates clean code |
| **⚙️ System Control** | *"Set volume to 70% / Mute audio / Turn off WiFi"* | Controls system volume, brightness, power |
| **🧠 Recall Memory** | *"What projects was I working on yesterday?"* | Retrieves facts from local persistent memory |
| **⏰ Reminders** | *"Remind me to drink water in 30 minutes"* | Creates native OS notifications |
| **🌤️ Weather** | *"What is the weather forecast for today?"* | Live weather report for your location |
| **🛫 Flight Search** | *"Find flights from Delhi to Dubai next Friday"* | Searches live prices and itineraries |

---

## ⌨️ Controls & Shortcuts

| Key | What it does |
|---|---|
| **F1** | Help |
| **Ctrl+K** | Find any action, setting, skill, routine or recent message |
| **Esc** | Stop Hexvert talking or working |
| **Alt+Shift+B** | Show or hide Hexvert from anywhere (changeable in Settings) |
| **F4** or **Alt+Shift+M** | Microphone on or off |
| **Ctrl+Space** (hold) | Push to talk, when it is on |
| **Ctrl+B** | Show or hide the side panels |
| **Ctrl+H** | Past conversations |
| **Ctrl+Shift+T** | Next unit |
| **F11** | Full screen |

On KDE Plasma these shortcuts work everywhere without setup. Other Wayland desktops ask once whether Hexvert may use its two global ones.
Everything else is in **⚙ Settings**, which has a search box.

---

## 📋 What you need

| | |
| --- | --- |
| **System** | Windows 10 or 11, macOS, Linux |
| **Python** | 3.11 or newer, only when you run from source |
| **Microphone** | Required for voice interaction (and for the wake word) |
| **Speakers** | Required for voice replies |
| **API Key** | Free Gemini API key (entered on first launch → `~/.config/hexvert/api_keys.json` on Linux, `%APPDATA%\Hexvert\api_keys.json` on Windows) |
| **GPU** | **Not required.** Everything is drawn in software |
| **Wake phrase** *(optional)* | One click in ⚙ → Controls. It fetches a 40 MB speech model once (Vosk, Apache 2.0) and then works without the internet |

---

## 🗂️ Project Structure

```
hexvert/
├── main.py                   # Core loop — Gemini Live session, audio I/O, tool dispatch
├── ui.py                     # The window: eye, chat, panels and settings
├── setup.py                  # OS-aware installer (checks Python & installs dependencies)
├── run.bat                   # 1-click Windows launcher
├── requirements.txt          # Python dependencies
├── .gitignore                # Protects API keys, TLS certs, and local memory
├── plugins/                  # Drop-in autonomous extensions
├── actions/                  # Built-in skills (search, vision, apps, system control, etc.)
├── memory/                   # Local persistent memory & configuration manager
└── core/                     # Voice synthesis, audio, and models
```

---

## 🔒 Your Data & Privacy

Hexvert has no server of its own, no telemetry and no account. Your settings, memory, history, notes and tasks are files on your computer.

**What leaves your computer:** Hexvert's thinking is done by the AI service you choose. With Gemini, your voice while Hexvert is listening, what you type, and any screenshot, camera picture, file or search result Hexvert needs for an answer are sent to Google under your own API key, and [Google's terms](https://ai.google.dev/gemini-api/terms) apply to them. With a local model such as Ollama, the text stays on your machine. Web search, weather and similar features contact the sites they need. When Hexvert starts it asks GitHub whether a newer version exists; you can switch that off in Settings.

**What never leaves it on its own:** the wake word is recognised locally, documents are searched locally (only the passages found go to the AI), and notifications are collected only if you switch that on.

- **API keys** are kept on this computer, never in the repository: `~/.config/hexvert/` on Linux.
- **Memory** is `~/.config/hexvert/memory/long_term.json` on Linux.

---

## 👤 Credits and licence

<!-- licence:start -->
Hexvert is made by [@helperxpl-prog](https://github.com/helperxpl-prog). It is licensed under CC BY-NC 4.0. The licence and the credits are in [LICENSE](LICENSE).
<!-- licence:end -->

More: [privacy notice](legal/PRIVACY.md) and [software by others in Hexvert](legal/THIRD_PARTY_NOTICES.txt).
