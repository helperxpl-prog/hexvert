"""
core/tool_runner.py — Runs what the model asks for and says honestly how it went.

Every call from the voice session and from the text providers goes through
`ToolRunner.run`, which gives back an Outcome: done, failed, or waiting for the
user to press CONFIRM. The tools of `actions/`, `plugins/` and `core/tools/`
are found here, next to the few that belong to the app itself.
"""
from __future__ import annotations

import difflib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Callable, Optional

from core import action_gate, confirm, tool_shelf, undo
from core.call_guard import CallGuard
from core.tool_host import DONE, FAILED, Outcome, ToolError, clean_schema, judge, load_actions, load_plugins
from core.steps import Steps
from core.tool_inputs import fit
from core.unit_modes import UNITS

log = logging.getLogger("hexvert.tools")

_TEMPORARY = re.compile(r"timed? ?out|temporar|connection (?:reset|refused|aborted|error)|network is unreachable"
                        r"|\b(?:429|502|503|504)\b|busy|try again|unavailable", re.I)
# Tools that only look something up, so a second try cannot do anything twice.
_SAFE_TO_REPEAT = {"web_search", "system_status", "recall_memory", "calendar_list", "list_tasks", "search_documents",
                   "read_document", "read_web_page", "look_up", "notification_digest"}
_ENOUGH = re.compile(r"\b(?:thanks?|thank you|thx|that(?:'s| is| will be) (?:all|it|enough)|that'll be all)\b", re.I)
_CLOSING = re.compile(r"\b(?:shut|close|quit|exit|power|off|offline|bye|goodbye|good night|terminate|kill|stop running)\b", re.I)


def _schema(name: str, description: str, required: tuple[str, ...] = (), **properties: Any) -> dict:
    fields = {k: {"type": "STRING", "description": v} if isinstance(v, str) else v for k, v in properties.items()}
    return {"name": name, "description": description,
            "parameters": {"type": "OBJECT", "properties": fields, "required": list(required)}}


# The app's own tools. screen_process, switch_unit and shutdown_app need the session,
# so the main loop registers them.
OWN_TOOLS = [
    _schema("screen_process",
            "Lets you see: takes one picture of the screen or the webcam and shows it to you. You are blind without it, "
            "so call it whenever the user asks about something they see. The camera view stays open until close_camera.",
            ("text",), text="What the user wants to know about the picture",
            angle={"type": "STRING", "enum": ["screen", "camera"]}),
    _schema("close_camera", "Closes the live camera view."),
    _schema("system_status", "Reads the computer's processor, memory, graphics, temperature and uptime."),
    _schema("manage_monitor",
            "Follows a topic in the news and tells the user once a day if there is something new. Not for crypto, "
            "shares or trading.", ("action",),
            action={"type": "STRING", "enum": ["add", "remove", "list"]}, topic="Such as space exploration"),
    _schema("manage_news", "Closes the news cards on screen, or opens one of them large.", ("action",),
            action={"type": "STRING", "enum": ["close_all", "open_fullscreen"]},
            index={"type": "INTEGER", "description": "Which card, counted from 1"}),
    _schema("shutdown_app",
            "Closes Hexvert itself. Only when the user clearly wants the assistant to quit, go offline or shut down, or "
            "says goodbye to it. Thanks, okay, stop, or that is all do not mean this, and neither does closing another program."),
    _schema("save_memory",
            "Quietly remembers a lasting fact about the user, such as their name, city, job, tastes, people, projects or "
            "plans. Not for passing things like searches or reminders. Write the value in English.",
            ("category", "key", "value"),
            category={"type": "STRING", "enum": ["identity", "preferences", "projects", "relationships", "wishes", "notes"]},
            key="Short name with underscores, such as favorite_food", value="The fact in a few words"),
    _schema("recall_memory",
            "Reads what is stored about the user. Call it before saying you do not know something personal, and for "
            "anything listed under ALSO STORED. Leave the query empty to read everything.", query="A name or a word"),
    _schema("undo",
            "Takes back the last thing you changed: a file you moved, made or wrote, or a setting such as volume or "
            "brightness. For the undo of the program on screen use computer_settings.",
            action={"type": "STRING", "enum": ["undo", "list"]}),
    _schema("do_steps",
            "Does a whole job of three or more steps that change something, such as setting up a project folder with its files. Look first "
            "(list, find, read), then give all the steps at once. The user sees the plan and says yes once; the app then runs every step in "
            "order and checks each. Not for one or two quick things, which you do directly, nor for sorting a folder, which organize_files does.",
            (), title="The job in a few words",
            steps={"type": "ARRAY", "description": "In order", "items": {"type": "OBJECT", "required": ["about", "tool", "inputs"], "properties": {
                "about": {"type": "STRING", "description": "What this step does, in the user's language"},
                "tool": {"type": "STRING", "description": "Name of one of your tools, also one behind special_tool"},
                "inputs": {"type": "STRING", "description": "Its inputs as a JSON object. {{1}} in a text stands for the result of step 1"}}}},
            action={"type": "STRING", "enum": ["start", "stop", "status"], "description": "start if left out; stop ends a running job"}),
    _schema("class_notes",
            "Listens to a class, lecture or meeting through the microphone and writes notes: summary, key points, things to do.", ("action",),
            action={"type": "STRING", "enum": ["start", "stop", "status", "retry"]}, title="For start, such as Physics, waves"),
    _schema("answer_plan",
            "Passes on the user's answer to a plan you asked about: yes begins it, no drops it. Only after the user has answered; "
            "the app checks their words itself.", ("answer",), answer={"type": "STRING", "enum": ["yes", "no"]}),
    _schema("switch_unit",
            "Changes which of your eight units you are: your way of working, voice and eye. These names are you, never programs or "
            "windows. Call it when the user asks for one, and by yourself, first, when a request belongs to another unit than "
            "the active one: " + "; ".join(f"{u.name}: {u.field}" for u in UNITS.values())
            + ". The answer says how to work from then on. Not for one quick action such as opening a program or the volume.",
            ("unit",), unit={"type": "STRING", "enum": list(UNITS)}),
]


class ToolRunner:
    def __init__(self, ui, *, speak: Callable[[str], None], say_line: Callable[[str], None],
                 actions_dir: Path, plugins_dir: Path) -> None:
        self._ui = ui
        self._speak = speak
        self._say_line = say_line
        self.guard = CallGuard()
        self.running = 0
        self.request = ""
        self._own: dict[str, Callable[[dict], Any]] = {
            "close_camera": self._close_camera, "system_status": self._system_status,
            "manage_monitor": self._monitor, "manage_news": self._news,
            "save_memory": self._remember, "recall_memory": self._recall, "undo": self._undo,
            "do_steps": lambda args: self.steps.plan(args),
            "answer_plan": lambda args: confirm.answer(str(args.get("answer") or "").strip().lower() == "yes"),
        }
        self.steps = Steps(self._check_step, self.run, ui.write_log)
        names = {t["name"] for t in OWN_TOOLS}
        self.actions = load_actions(actions_dir, names)
        self.plugins = load_plugins(plugins_dir, names | self.actions.names(),
                                    notify=lambda text: ui.write_log(f"SYS: {text}"))

    def register(self, name: str, handler: Callable[[dict], Any]) -> None:
        self._own[name] = handler

    def new_request(self, text: str = "") -> None:
        self.request = text or ""
        self.guard.new_request()

    # ── What the model is offered ──

    def declarations(self) -> list[dict]:
        from core.tools.schemas import AI_TOOLS, to_gemini_function_declarations
        extra = to_gemini_function_declarations(list(AI_TOOLS))
        return [clean_schema(d) for d in (*OWN_TOOLS, *extra, *self.actions.declarations(), *self.plugins.declarations())]

    def _inputs_of(self, name: str) -> dict:
        """What the tool declares as its inputs; {} for a name that does not exist."""
        return next((d.get("parameters") or {} for d in self.declarations() if d["name"] == name), {})

    def _unwrap(self, name: str, args: dict) -> tuple[str, dict]:
        """The tool that is really meant, with its inputs in the form it wants."""
        if name == tool_shelf.NAME:
            try:
                name, args = tool_shelf.unpack(args)
            except ValueError as exc:
                raise ToolError(f"Nothing was done: inputs must be a JSON object ({exc}). Call it again.") from exc
        args = fit(self._inputs_of(name), args)
        if name == "send_message":
            name, args = self._messenger(args)
        return name, args

    def _check_step(self, name: str, args: dict) -> tuple[str, dict]:
        """For a plan: the call as it will be made. Says what is wrong before the user is asked."""
        known = {d["name"]: d.get("parameters") or {} for d in self.declarations()}
        if name not in known:
            near = difflib.get_close_matches(name, known, 3, 0.5)
            raise ToolError(f"there is no tool called {name or '(no name)'}" + (f", perhaps {' or '.join(near)}" if near else ""))
        args = fit(known[name], args)
        lacking = [k for k in known[name].get("required") or [] if args.get(k) in (None, "", [])]
        if lacking:
            raise ToolError(f"{name} also needs {', '.join(lacking)}")
        return name, args

    def _messenger(self, args: dict) -> tuple[str, dict]:
        """WhatsApp and Discord have a plugin of their own, which can do more."""
        from core.chat_sender import which
        chat, who, text = which(str(args.get("platform") or "")), args.get("receiver"), args.get("message_text")
        for app, plugin, inputs in (("whatsapp", "whatsapp_send_message", {"action": "send", "contact": who, "message": text}),
                                    ("discord", "vesktop_messenger", {"recipient": who, "message": text, "auto_send": True})):
            if chat == app and who and text and self.plugins.usable(plugin):
                return plugin, inputs
        return "send_message", args

    def scheduling(self, name: str) -> Optional[str]:
        return self.actions.scheduling(name) or self.plugins.scheduling(name)

    # ── Running ──

    def run(self, name: str, args: Optional[dict] = None) -> Outcome:
        """Run one call, with everything that must be checked around it."""
        args = dict(args or {})
        self.running += 1
        started = time.monotonic()
        try:
            try:
                name, args = self._unwrap(name, args)
            except ToolError as exc:
                return Outcome(FAILED, str(exc))
            outcome = self.guard.before(name, args)
            if outcome is None:
                outcome = self._attempt(name, args)
                if not outcome.ok and name in _SAFE_TO_REPEAT and _TEMPORARY.search(outcome.text):
                    log.info("%s failed for the moment, trying again: %s", name, outcome.text[:120])
                    time.sleep(1.0)
                    outcome = self._attempt(name, args)
                self.guard.after(name, args, outcome)
        finally:
            self.running -= 1
        # Only the names of the arguments: their values can be private.
        log.info("tool %s(%s) %s: %.1f s%s", name, ", ".join(sorted(args)), outcome.status, time.monotonic() - started,
                 f", {outcome.text[:160]}" if outcome.status == FAILED else "")
        return outcome

    def _attempt(self, name: str, args: dict) -> Outcome:
        try:
            held = action_gate.check(name, args, lambda: self._confirmed(name, args))
            if held is not None:
                return judge(held)
            return self._perform(name, args)
        except ToolError as exc:
            return Outcome(FAILED, str(exc))
        except Exception as exc:
            log.exception("%s broke", name)
            return Outcome(FAILED, f"{name} hit an error and may not have finished: {type(exc).__name__}: {exc}")

    def _confirmed(self, name: str, args: dict) -> str:
        outcome = self._perform(name, args)
        if not outcome.ok:
            raise ToolError(outcome.text)
        return outcome.text

    def _perform(self, name: str, args: dict) -> Outcome:
        from core.tools.schemas import AI_TOOLS
        if name in self._own:
            answer = self._own[name](args)
            return answer if isinstance(answer, Outcome) else judge(answer)
        if name in AI_TOOLS:
            from core.tools.router import build_default_router
            result = build_default_router(player=self._ui, say=self._say_line).dispatch(name, args)
            if not result.ok:
                return Outcome(FAILED, result.stderr or result.stdout or "It did not work.")
            return Outcome(DONE, result.stdout or json.dumps(result.data, ensure_ascii=False, default=str))
        for tools in (self.actions, self.plugins):
            if tools.has(name):
                if name == "file_processor" and not args.get("file_path") and self._ui.current_file:
                    args["file_path"] = self._ui.current_file
                outcome = tools.run(name, args, player=self._ui, speak=self._speak)
                if name == "web_search" and outcome.status == DONE:
                    self._show_search(args, outcome.text)
                return outcome
        known = [d["name"] for d in self.declarations()]
        near = difflib.get_close_matches(name, known, 3, 0.5)
        return Outcome(FAILED, f"There is no tool called {name}." + (f" Did you mean {' or '.join(near)}?" if near else ""))

    def _show_search(self, args: dict, text: str) -> None:
        about = str(args.get("query") or ", ".join(map(str, args.get("items") or [])))
        mode = str(args.get("mode") or "search").upper()
        self._ui.show_content(f"{mode} — {about[:38]}" if about else mode, text)

    # ── The app's own tools ──

    def user_wants_to_quit(self) -> bool:
        """False when the request reads like a thank-you rather than like closing the app."""
        return not (_ENOUGH.search(self.request) and not _CLOSING.search(self.request))

    def _close_camera(self, _args: dict) -> str:
        self._ui.stop_camera_stream()
        return "The camera is off."

    def _system_status(self, _args: dict) -> str:
        from actions.system_monitor import get_system_status
        return json.dumps(get_system_status(), ensure_ascii=False, default=str)

    def _monitor(self, args: dict) -> str:
        from actions.background_monitor import add_monitor, list_monitors, remove_monitor
        action, topic = str(args.get("action") or "list").strip().lower(), str(args.get("topic") or "").strip()
        if action == "list":
            return f"Topics followed: {', '.join(list_monitors()) or 'none'}."
        if not topic or action not in ("add", "remove"):
            raise ToolError("Say whether to add or remove, and which topic.")
        return (add_monitor if action == "add" else remove_monitor)(topic)

    def _news(self, args: dict) -> str:
        if "open" not in str(args.get("action")):
            self._ui.close_all_news()
            return "The news cards are closed."
        if not self._ui.open_news_fullscreen(int(args.get("index") or 1) - 1):
            raise ToolError("There is no such news card on screen.")
        return "The story is open in full screen."

    def _remember(self, args: dict) -> str:
        from memory.memory_manager import remember
        key, value = str(args.get("key") or "").strip(), str(args.get("value") or "").strip()
        if not key or not value:
            raise ToolError("Nothing was saved: the key or the value is missing.")
        return remember(key, value, str(args.get("category") or "notes"))

    def _recall(self, args: dict) -> str:
        from memory.memory_manager import search_memory
        return search_memory(str(args.get("query") or ""))

    def _undo(self, args: dict) -> str:
        if str(args.get("action") or "").strip().lower() != "list":
            return undo.undo_last()
        changes = undo.history()
        return "Can be undone, newest first: " + "; ".join(changes) if changes else "There is nothing to undo yet."
