<img src="config/hexvert.png" alt="Hexvert logo" width="128">

# Hexvert

A voice assistant for your computer. It hears you, sees your screen when you ask, answers out loud, and does things for you: opens apps, changes settings, keeps your to-do list, finds things in your documents. It runs on Windows, macOS and Linux with your own free Gemini API key. There is no Hexvert account and no subscription.

Up to version 1.1 this app was called BT-7274. Your settings, keys, memory and history move over by themselves the first time Hexvert starts, and the old folders stay where they are.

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
| 👁️ Eight units | Hexvert, Prism, Kiln, Quill, Dart, Tempo, Anvil and Loom: each has its own eye, voice and way of working |
| ✅ To-do list | *"Add buy milk to my list, remind me at 6"*. Hexvert reminds you when it is due |
| 🗓️ Calendar and notes | Hexvert's own calendar on your computer, and daily notes in any Markdown or Obsidian folder |
| 🔎 Document search | *"Find where my notes talk about entropy"*, in the folders you choose |
| 🏠 Smart home | Lights, plugs, fans and scenes through your own Home Assistant |
| 🔔 Missed notifications | *"What did I miss?"* (Linux, off until you switch it on) |
| ▶️ Routines | *"Start study mode"*: one phrase opens apps, starts a timer and silences notifications |
| ✋ Interrupt by talking | Talk over Hexvert and it stops to listen. Optional, for headphones |
| 🛡️ Risky steps wait for you | Messages, code and other risky actions run only after you click |

### Core Features
| Feature | Description |
|---|---|
| 🧑‍🎤 Holographic Avatar | An animated human head in the HUD — real facial geometry, lit and drawn in software, no GPU or extra packages |
| 👄 Real Lip-Sync | ~50 mouth shapes a second from the audio's formants **and** the transcript — closures, spreads and rounds, not a volume meter |
| 🌍 Language-Free Mouth | Articulation is derived by Unicode reduction, so Latin, Cyrillic and Greek scripts all work from one rule set — and scripts that hide pronunciation fall back cleanly |
| 🙂 Facial Acting | Brows track the phrase, gaze saccades between fixations, natural blinking, a small nod on stressed syllables |
| 😐 Face as Status | Looks away while thinking, meets your eyes while listening, lids fall while asleep, glances down at new content |
| 🎚️ Push-to-Talk | Hold **Ctrl+Space** and the mic opens — closed the rest of the time. Truly global on Windows, window-scoped elsewhere |
| 🔇 Self-Echo Guard | Never answers its own last sentence: the tail of its own voice is recognised and dropped without muting you |
| 🪪 Runtime Self-Knowledge | Name, OS, abilities **and limits** are generated from the live system each session — rename it or add a plugin and it knows |
| 🎙️ Wake Word | Local wake phrase, **"Hey Marvin"** out of the box — sleeps until called, auto-sleeps after 2 min of silence, and never streams audio while asleep |
| ⚡ Instant Acknowledgment | Speaks a short, context-aware reply in **your language** the instant a longer task starts — no more silent waiting |
| 🚀 Faster Live Engine | Runs on **Gemini 3.1 Flash Live** — roughly 2× faster time-to-first-word than the previous model |
| 🧩 Self-Describing Skills | Actions and plugins share one shape (`TOOL` / `PLUGIN` dict + `run()`), auto-discovered at launch — adding a skill is a single file |
| 🧠 Recallable Memory | No size limit and nothing silently forgotten — the prompt carries what fits, the rest is looked up on demand from a local search |
| 👁️ Memory Panel | See every fact Hexvert has stored about you, when it learned it, and delete any of it in one click |
| ↩️ Undo | Take back what the assistant did — files it moved, renamed, created or wrote, and settings it changed |
| ⚠️ Real Confirmation | Shutdown, restart, WiFi, sending messages and running code wait for a button **you** press — the model cannot confirm its own actions |
| 🎧 Audio Device Picker | Choose the microphone and speakers by name, filtered to the short list your OS shows — and measured, so every entry actually works |
| 🔗 Session Continuity | A dropped connection, a voice change or a device change no longer wipes the conversation |
| 🧩 Plugin System | Drop a single `.py` file into `plugins/` — Hexvert learns a new skill on next launch |
| 🎙️ Real-time Voice | Ultra-low latency conversation in any language via Gemini Live API |
| 🎨 Live Theming | Recolour the entire HUD from a hue wheel or hex — the avatar retints with it |
| 〰️ Reactive HUD | Waveform pulses to real audio — your mic while listening, Hexvert while speaking |
| 🎙️ Voice Picker | Choose from 5 native Gemini voices and switch live from the UI — no restart |
| ♾️ Unlimited Sessions | Sliding-window context compression — one conversation can last for hours |
| 🖥️ System Control | Launch apps, adjust volume/brightness, WiFi, shortcuts, power — all by voice |
| 🧩 Autonomous Tasks | High-level planning for complex multi-step goals via agent mode |
| 👁️ Visual Awareness | Screen capture and webcam vision piped into your main Gemini session, labelled by source |
| 🧠 Persistent Memory | Deeply remembers projects, preferences, and personal context across sessions |
| ⌨️ Hybrid Input | Seamlessly switch between keyboard typing and voice commands |
| 🌅 Morning Briefing | On first boot: greets you, reads the time, recaps yesterday, and fetches live news |
| 🔔 Proactive 2.0 | Time-aware, context-aware check-ins — knows the time of day, your projects, and what you've been discussing |
| 🗓️ Session Memory | Summarises each conversation and mentions it naturally next morning — consumed after use, never repeats |
| 👁️‍🗨️ Background Monitoring | User-configured topic watching — checks for new headlines once a day and alerts naturally |
| 📊 Hardware Monitoring | Continuous CPU, RAM, GPU and temperature telemetry with localized voice alerts |
| 🌤️ Weather Report | Live weather data for your city, personalized from memory |
| 🗺️ Dynamic Content Panel | Scrollable display layer beneath the HUD that renders web results, news, and search data |
| 🔍 Multi-Mode Web Search | `news` / `research` / `price` / `compare` / `search` — Gemini Grounded first, DDG fallback |
| ⏰ Smart Reminders | OS-native scheduled notifications (Windows Task Scheduler / macOS LaunchAgent / Linux systemd) |
| ✈️ Flight Finder | Live flight price and availability lookup |
| 🎮 Game Updater | Checks and triggers game updates on Steam and Epic Games on demand |
| 📂 File Processor | Read, summarize, and answer questions about local files |
| 💻 Code Helper | Inline code review, debugging, and generation |
| 🌐 Browser Control | Open URLs, navigate tabs, and interact with the browser by voice |
| 📨 Send Message | Compose and send messages through WhatsApp, Telegram, and more |
| 🎬 YouTube Control | Search, play, and control YouTube playback by voice |
| 🖱️ Desktop Control | Taskbar, window management, and desktop-level operations |
| 🧑‍💻 Silent Language Memory | Detects spoken language on first use — all future sessions adapt automatically |
| ⚡ Auto-Start on Boot | Registers with the OS startup system (registry / LaunchAgent / .desktop) |
| 📋 Clipboard Intelligence | Copy any text → floating panel with Translate / Summarise / Explain / Fix |
| 🪪 Assistant Customization | Change the assistant name, your name, voice, and colour from the UI — takes effect immediately |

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
3. On first launch, enter your free Gemini API key from [Google AI Studio](https://aistudio.google.com/app/apikey) and click **`▸ INITIALISE SYSTEMS`**.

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

## 📋 Requirements

| Requirement | Details |
| --- | --- |
| **OS** | Windows 10/11, macOS, or Linux |
| **Python** | 3.11, 3.12 or 3.13 |
| **Microphone** | Required for voice interaction (and for the wake word) |
| **Speakers** | Required for voice replies |
| **API Key** | Free Gemini API key (entered on first launch → `~/.config/hexvert/api_keys.json` on Linux, `%APPDATA%\Hexvert\api_keys.json` on Windows) |
| **GPU** | **Not required.** Everything is drawn in software |
| **Wake word** *(optional)* | One click in ⚙ → Controls when you run from source (`openwakeword`, fully local). There is no ready-made "Hey Hexvert" model, so the phrase is **"Hey Marvin"**. If you train a model for another phrase, put its `.onnx` file in a `wakeword` folder next to your settings |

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
└── core/                     # Voice synthesis, audio DSP, visemes, and models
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

Hexvert is made by [@helperxpl-prog](https://github.com/helperxpl-prog) and is based on the **Mark** assistant by [FatihMakes](https://github.com/FatihMakes). Like Mark, it is licensed under [CC BY-NC 4.0](LICENSE): you may use, change and share it with credit, but not commercially.
