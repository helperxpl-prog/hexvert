"""actions/weather_report.py — Opens the weather for a place in the browser."""
from __future__ import annotations

import webbrowser
from urllib.parse import urlencode

from core.tool_host import ToolError


def weather_report(parameters: dict, player=None) -> str:
    place = str(parameters.get("city") or "").strip()
    day = str(parameters.get("time") or "today").strip()
    if not place:
        raise ToolError("The city is missing. Ask the user which one.")
    if not webbrowser.open("https://www.google.com/search?" + urlencode({"q": f"weather in {place} {day}"})):
        raise ToolError("The browser did not open. Use web_search to find the forecast and read it out instead.")
    if player:
        player.write_log(f"SYS: Weather for {place}, {day}")
    return f"The weather for {place}, {day}, is open in the browser. You cannot see it, so do not guess the numbers."


TOOL = {
    "name": "weather_report",
    "description": "Shows the weather for a city in the browser. To say the weather out loud, use web_search.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "city": {"type": "STRING"},
            "time": {"type": "STRING", "description": "today (default), tomorrow, this weekend, ..."},
        },
        "required": ["city"],
    },
    "handler": weather_report,
}
