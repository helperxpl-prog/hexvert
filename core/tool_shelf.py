"""
core/tool_shelf.py — Keeps the list of tools the model sees short.

Every tool described to the model costs part of every request, and a free key
has a limit per minute. The model also chooses better from a short list. So the
tools that are needed once in a while are described in one line each, and all of
them are called through one tool, `special_tool`. `ToolRunner` unpacks such a
call before anything is checked, so for the rest of the app it is an ordinary one.
"""
from __future__ import annotations

import json
from typing import Any, Collection, Iterable

NAME = "special_tool"

# What each one does, then its inputs. A question mark means it may be left out.
SHELF: dict[str, str] = {
    "arduino_compile_and_upload": "write an Arduino sketch and compile it: sketch_name, code, upload?, fqbn?, port?",
    "arduino_list_boards": "connected Arduino boards and their ports",
    "class_notes": "listen to a class or meeting and write notes with summary and things to do: action (start, stop, status, retry), title?",
    "close_camera": "close the live camera view",
    "convert_file": "Word, PowerPoint, Excel to PDF, PDF to Word, Markdown to Word or PDF, CSV to Excel and back: "
                    "source_path, target (pdf, docx, xlsx, csv)",
    "create_pptx": "make a PowerPoint: title, slides [{layout: title|section|bullets|two_column|cards|table|chart, title, "
                   "bullets, notes}], path?, theme? (executive, obsidian, minimal), open_after?",
    "create_skill": "save a new skill: name, display_name, description, triggers [..], instructions",
    "delete_task": "remove a to-do item: task_id_or_title",
    "desktop_control": "the desktop: action (wallpaper, wallpaper_url, organize, clean, list, task), path?, url?, mode? "
                       "(smart, by_type, by_date), only?, except?, task? (in words)",
    "desktop_suite": "action (bluetooth, mic, dnd, power_profile, sleep, preset, note_add, note_read, clipboard_get, "
                     "clipboard_set, workout_status, workout_log), target? (on, off, toggle, performance, balanced, "
                     "power-saver, study, gaming, coding, or the text)",
    "dev_agent": "write, run and repair a whole program of several files: description, language?, project_name?",
    "edit_docx": "change a Word file: path, operations [{op: replace, old, new} | {op: append_section, heading, paragraphs} | "
                 "{op: insert_section, after_heading, heading, paragraphs} | {op: update_table_cell, table_index, row, col, "
                 "value} | {op: rewrite_paragraph, match, new_text}]",
    "edit_pptx": "change a PowerPoint: path, operations [{op: add_slide, title, bullets, notes} | {op: edit_slide, "
                 "slide_number, title, bullets} | {op: delete_slide, slide_number} | {op: reorder_slides}]",
    "edit_xlsx": "change an Excel file: path, operations [{op: set_cell, sheet, cell, value} | {op: append_rows, sheet, rows} "
                 "| {op: add_sheet, name, headers, rows} | {op: rename_sheet, sheet, new_name}]",
    "expiry_dates": "when bills are due and warranties, documents, food or subscriptions run out, with reminders before: action (add, list, "
                    "remove), what?, date? (2027-01-31), kind? (bill, warranty, document, food, subscription, other), days_before?",
    "flight_finder": "flights with times and prices: origin, destination, date, return_date?, passengers?, cabin? (economy, "
                     "premium, business, first)",
    "game_updater": "Steam and Epic: action (update, install, list, download_status, schedule, cancel_schedule), "
                    "platform? (steam, epic, both), game_name?, hour?, minute?, shutdown_when_done?",
    "habitat_control": "smart home lights, plugs, fans and scenes: command, such as 'turn on desk lamp'",
    "hand_gestures": "control by hand in front of the camera: action (on, off, toggle, status)",
    "list_available_skills": "the skills that can be loaded",
    "load_skill": "load the instructions of a skill: skill_name",
    "manage_monitor": "daily news about a topic: action (add, remove, list), topic?",
    "manage_news": "the news cards on screen: action (close_all, open_fullscreen), index?",
    "morning_rundown": "the day at a glance: weather, calendar, tasks, bills, headlines; for 'good morning' too",
    "notification_digest": "desktop notifications the user missed",
    "organize_files": "sort the files of a folder such as Downloads into School, Bills, Photos and so on, after one yes: folder, "
                      "only? [endings, kinds or words, such as zip, images, screenshots, invoice], except? [the same], newer_than_days?, older_than_days?, "
                      "into? (one folder for all of them), mode? (smart, by_type, by_date), custom_operations? [{src, dst}] for the user's own way of sorting or to rename many files. Without only or except it sorts ALL files, so pass on every limit the user names",
    "pc_doctor": "why the computer is slow, hot or full",
    "protocol_control": "focus mode and pomodoro timer: action (focus, normal, start_pomodoro, pause_pomodoro, stop_pomodoro, status)",
    "snooze_task": "remind later of a to-do item: task_id_or_title, minutes",
    "spending": "what the user spends: action (add, total, list, remove), amount?, what?, category? (food, groceries, transport, shopping, bills, "
                "study, health, fun, gifts, other), currency?, date?, period? (today, week, month, year, all), since?",
    "study_cards": "flashcards and quizzes: action (make, quiz, answer, decks, daily, delete), deck?, file? (the PDF to make them from), count?, "
                   "cards? [{q, a}], card? (number), knew? (true, false), daily_at? (18:30)",
    "toggle_cpu_boost": "CPU or turbo boost: state (on, off, toggle, status)",
    "vault_note": "the user's daily note: action (daily, search), text",
    "vesktop_messenger": "only type into a Discord chat, without sending (to send, use send_message): recipient, message, auto_send false",
    "vesktop_send_message": "only open a Discord chat (to send, use send_message): action search, target",
    "weather_report": "show the weather page in the browser: city, time?",
    "whatsapp_send_message": "action open: WhatsApp; action reply: answer in the open chat, with message",
}


def compact(declarations: Iterable[dict], keep: Collection[str] = ()) -> list[dict]:
    """The same tools, with the seldom used ones, except those in `keep`, behind `special_tool`."""
    declarations = list(declarations)
    shelved = sorted(d["name"] for d in declarations if d["name"] in SHELF and d["name"] not in keep)
    if len(shelved) < 2:
        return declarations
    about = "Everything else you can do. Choose the name and give its inputs.\n" + "\n".join(f"{n}: {SHELF[n]}" for n in shelved)
    return [d for d in declarations if d["name"] not in shelved] + [{
        "name": NAME, "description": about,
        "parameters": {"type": "OBJECT", "required": ["name"], "properties": {
            "name": {"type": "STRING", "enum": shelved},
            "inputs": {"type": "STRING", "description": "The inputs as a JSON object, such as {\"city\": \"Pune\"}"}}},
    }]


def unpack(args: dict) -> tuple[str, dict]:
    """The real name and inputs of a `special_tool` call. ValueError when the inputs cannot be read."""
    given: Any = args.get("inputs")
    if isinstance(given, str) and given.strip():
        given = json.loads(given, strict=False)
    if given and not isinstance(given, dict):
        raise ValueError("not an object")
    beside = {k: v for k, v in args.items() if k not in ("name", "inputs")}     # sometimes they are put next to the name
    name, inputs = str(args.get("name") or "").strip(), {**beside, **(given or {})}
    return unpack(inputs) if name == NAME and "name" in inputs else (name, inputs)      # sometimes it is put into itself
