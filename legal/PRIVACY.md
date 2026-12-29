# Hexvert Privacy Notice

Version 1.0, 29 December 2026

This notice is about the Hexvert desktop app by helperXpl.

## In short

- Hexvert has no server and no account, and contains no advertising, tracking or usage statistics. We do not receive your voice, your chats, your files or your keys.
- What Hexvert needs for an answer goes from your computer straight to the AI service you have chosen, under your own key. With Google Gemini that includes your voice, and also pictures of your screen or camera when a request needs them.
- Settings, chats and memory are stored on your own computer, and you can delete them.

## What goes to the AI service

You choose the service in Settings under AI PROVIDER. It can be Google Gemini, Groq, OpenRouter, a compatible service at an address you enter, or a model on your own computer (Ollama, LM Studio). It receives:

- what you say. With Gemini Live, the sound of your microphone is sent to Google the whole time the microphone is on and Hexvert is listening, not only while you give a command, so anyone near you can be heard too. While Hexvert is muted, sleeping, or waiting for "Hey Hexvert", and while push-to-talk is on and its key is not held, no sound is sent;
- what you type;
- a picture of your screen or camera, when a request needs one, for example "what is on my screen?". If you ask about "this" or a window, the name of the window in front is sent as well, and the text you had selected or copied when you used the function that attaches it;
- the contents of files, web pages, videos' subtitles and documents that you ask about. From the folders you let Hexvert search, only the passages that were found are sent;
- the results of the steps Hexvert carries out for you, such as the names of files it found or the entries of your calendar;
- what Hexvert remembers about you, and a digest of recent conversations, so that it can take them into account;
- at the end of a longer conversation, its text, to have a summary written.

Hexvert also uses the AI service without being asked: for the morning briefing (tasks, calendar, state of the computer), for news on topics you follow, for warnings about the computer, and when it starts a conversation after a silence. When missed notifications are collected (off at first, Linux only), they are sent only when you ask what you missed.

If a model on your own computer does the thinking, these things stay on the computer. Some features ask Google Gemini all the same when a Gemini key is stored, for example web search and the reading of pictures. Remove the key if you do not want that.

### What Google does with it

Google's terms apply: https://ai.google.dev/gemini-api/terms and https://policies.google.com/privacy

As of this notice, they say that with a **free** Gemini key Google may use what you send and the answers to improve its products, that people may read them, and that you should not send sensitive, confidential or personal information. With a **paid** plan Google does not use them to improve its products, but keeps them for a limited time to detect misuse. For questions answered with Google Search, Google keeps the question and the answer for 30 days. The terms of Groq, OpenRouter or another service apply if you use that one.

### The privacy button

The button in the title bar has three positions. GUARDED (the usual one) removes things that look like keys and passwords from requests you type during a live conversation. RELAXED does not. STRICT keeps typed requests from being sent during a live conversation with Gemini. **STRICT does not turn off the microphone and does not stop the other features in this notice.** To send nothing, mute Hexvert or choose a model on your own computer and remove your keys. No filter finds every secret, so do not say or type passwords.

## Other places Hexvert connects to

Each of them sees your internet address and what is listed here, and has its own privacy rules.

- **GitHub**: at each start, a question whether there is a newer version. It contains no information about you. You can switch it off in Settings ("Tell me when a new version is out").
- **Web search**: your search words go to Google through Gemini, or to DuckDuckGo and other search engines.
- **YouTube, Google Flights, Steam**: what you search for there, when you ask for a video, a flight or a game.
- **Websites** that you have Hexvert open or read.
- **Voices**: with the voice engine Edge, the text of the answers goes to Microsoft; with ElevenLabs or Fish Audio, to that company. With Gemini voices it is Google. Piper and the voices of your system work on your computer.
- **Messages** you send with WhatsApp, Discord or another app go through that app.
- **Smart home**: commands go to the Home Assistant address you entered.
- **Email**: only if you have set up a mailbox yourself in Hexvert's environment settings. Hexvert then asks your mail server for unread messages for the briefing.
- **alphacephei.com**: once, to fetch the speech model, when you switch on "Hey Hexvert".
- **Plugins and skills** that you add yourself can connect to other places. We have no influence on them.

## Microphone, camera and screen

- **Microphone**: Hexvert listens after it starts, unless it is muted, push-to-talk is on, or it waits for "Hey Hexvert". That phrase is recognised on your computer. Hexvert does not store sound recordings of you.
- **Camera**: used when you ask for it, or when you switch on the hand gestures, the camera picture or the automatic pause. Gestures are recognised on your computer. So that only you can steer with gestures, Hexvert compares faces with the first face it sees. The measurements for this stay in memory, are never written to disk or sent, and are gone when Hexvert closes. If you do not want this, leave gestures off or switch the owner lock off.
- **Screen**: pictured when you ask about it. When you use the capture button, the picture is also saved; Hexvert keeps the last 10.

## What is stored on your computer

- **Settings and keys.** Keys and passwords you enter in Settings are stored encrypted. The key for that encryption is on the same computer, so anyone who can use your user account can use them too.
- **Chats**, in text. You can switch this off in the History window (Ctrl+H).
- **Memory**: facts about you that you mention, preferences, and short summaries of conversations.
- **Tasks, notes, calendar, routines, statistics about your documents for the search**, if you use them.
- **Copies of files** from before Hexvert changed them, so that it can undo or restore them.
- **Log files** with technical events, up to about 20 MB. They can contain names of files, windows and searches.
- **Browser profiles** with sign-ins, if you let Hexvert steer a browser.

These files are not encrypted, except for the keys. Hexvert deletes old log files, screen pictures and undo copies by itself. The rest stays until you delete it.

| | Windows | Linux | Mac |
|---|---|---|---|
| Settings, keys, memory, logs | `%APPDATA%\Hexvert` | `~/.config/hexvert` | `~/Library/Application Support/Hexvert` |
| Chats, tasks, notes, undo copies | `%LOCALAPPDATA%\Hexvert` | `~/.local/share/hexvert` | the same folder |
| Browser profiles | `.hexvert_profiles` in your user folder | `~/.hexvert_profiles` | `~/.hexvert_profiles` |

Documents Hexvert writes for you are in the folder you chose, usually `Hexvert` in your documents.

## How to delete it

- One chat or all: History window (Ctrl+H), "Delete" or "Delete all".
- Things Hexvert remembers: Settings, "WHAT Hexvert REMEMBERS".
- Everything: close Hexvert and delete the folders in the table. **Uninstalling Hexvert does not delete them.** If you used the app when it was still called BT-7274, delete the folders with the name `bt-7274` in the same places too, and `.bt_profiles`.
- What an AI service or another company has received can only be deleted there. For Google, start at https://myaccount.google.com and https://aistudio.google.com.

## If you buy Hexvert or write to us

We hold no data about you from the app, so there is nothing of it that we could look up, correct or delete for you. We do receive:

- **when you buy Hexvert**: what the shop passes on to us about the purchase, such as your name, your email address, and what you paid and when. We use it to give you your copy, handle refunds and keep the accounts. The shop and the payment service have their own privacy notices;
- **when you write to us**: your address and what you write. We use it to answer you. Our mailbox is with Google (Gmail).

We do not sell this data or use it for advertising. We delete it when it is no longer needed for these purposes, unless the law requires us to keep it longer.

You can write to {contact} to:

- learn which data about you we have, and who has received it;
- have it corrected, completed or deleted;
- take back a consent you have given. That is as easy as giving it, and does not affect what happened before;
- name a person who may use these rights for you if you die or can no longer do so;
- complain about how we handle your data.

Write from the address you used with us, so that we can find your data. We answer as soon as we can, and within 90 days at the latest, or sooner where the law where you live says so.

We are in {country}. Its Digital Personal Data Protection Act, 2023 gives you these rights by law from May 2027; we grant them already now. If our answer does not settle a complaint, you can then turn to the Data Protection Board of India. If you live elsewhere, for example in the European Union or the United Kingdom, you may have further rights and can complain to the data protection authority there. This notice does not take any of them away.

## People under 18

Hexvert is not meant for people under 18, and we do not knowingly collect data about them. If you believe that someone under 18 has bought Hexvert or written to us, tell us and we delete the data.

## Changes and contact

If the app starts to handle data differently, we change this notice together with the app. The notice that comes with your version is the one that describes it.

Contact: {contact}
