"""actions/flight_finder.py — Flights for a route and a day, read from Google Flights."""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from datetime import date, datetime, timedelta
from typing import Any

from core import gemini
from core.platform import get_platform_adapter
from core.tool_host import ToolError
from core.user_folders import folder

log = logging.getLogger("hexvert.flights")

_CABINS = {"economy": "", "premium": "premium economy", "business": "business class", "first": "first class"}
_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_SHAPES = ("%Y-%m-%d", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%Y", "%d %B", "%d %b", "%B %d", "%b %d")


def when(text: str, today: date | None = None) -> date:
    """'tomorrow', 'next friday', '5 March', '2027-03-05'. A day without a year is the next one to come."""
    today = today or date.today()
    low = re.sub(r"(?<=\d)(st|nd|rd|th)\b|,|\bof\b", " ", text.strip().lower())
    low = " ".join(low.split())
    simple = {"today": 0, "tonight": 0, "tomorrow": 1, "day after tomorrow": 2, "the day after tomorrow": 2, "next week": 7}
    if low in simple:
        return today + timedelta(days=simple[low])
    ahead = re.fullmatch(r"in (\d+) (day|week)s?", low)
    if ahead:
        return today + timedelta(days=int(ahead[1]) * (7 if ahead[2] == "week" else 1))
    named = re.fullmatch(r"(?:(?:on|this|next|coming) )?(\w+)", low)
    if named and named[1] in _DAYS:
        return today + timedelta(days=(_DAYS.index(named[1]) - today.weekday() - 1) % 7 + 1)
    for shape in _SHAPES:
        has_year = "%Y" in shape
        try:                                    # a leap year, so that 29 February can be read
            day = datetime.strptime(low if has_year else f"{low} 2028", shape if has_year else f"{shape} %Y").date()
        except ValueError:
            continue
        if has_year:
            return day
        for year in range(today.year, today.year + 5):
            try:
                if day.replace(year=year) >= today:
                    return day.replace(year=year)
            except ValueError:
                continue
    answer = gemini.text(f"Today is {today:%A %Y-%m-%d}. Which date is '{text}'? Answer with the date as YYYY-MM-DD only.", tier=gemini.FAST)
    found = re.search(r"\d{4}-\d\d-\d\d", answer)
    if not found:
        raise ToolError(f"Which day is '{text}'? Ask the user for the date.")
    return date.fromisoformat(found[0])


def _address(start: str, goal: str, leave: date, back: date | None, people: int, cabin: str) -> str:
    words = f"flights from {start} to {goal} on {leave}" + (f" returning {back}" if back else " one way")
    words += (f" for {people} adults" if people > 1 else "") + (f" {_CABINS[cabin]}" if _CABINS[cabin] else "")
    return "https://www.google.com/travel/flights?" + urllib.parse.urlencode({"q": words, "hl": "en"})


def _search(page: Any, start: str, goal: str) -> tuple[str, str]:
    """(text, address) of the results. The address fills in the day, the travellers and the cabin; the cities are typed."""
    if "/sorry/" in page.url:                       # Google wants a person here; that is for the user, not for us
        raise ToolError("Google asks for a check that a person is there")
    for field, city in (("Where from?", start), ("Where to?", goal)):
        page.get_by_role("combobox", name=field).first.click(timeout=6000)
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.type(city, delay=30)
        first = page.get_by_role("option").first
        first.wait_for(timeout=6000)
        page.wait_for_timeout(500)                  # the list still changes while it is being filled
        first.click()
        page.wait_for_timeout(300)
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Search").filter(visible=True).first.click(timeout=4000)
    text = ""
    for _ in range(30):
        page.wait_for_timeout(500)
        text = page.inner_text("body")
        if re.search(r"(?i)\b(nonstop|\d stops?)\b\n|no results returned|something went wrong", text):
            break
    return text, page.url


_WANTED = ('Answer with JSON only, a list of at most five, the best first: [{"airline": "", "departure": "HH:MM", "arrival": "HH:MM", '
           '"duration": "", "stops": 0, "price": "with currency"}]. Use only what is written there. [] if there are none.')


def _read(page: str, route: str) -> list[dict]:
    answer = gemini.text(f"This is the text of a Google Flights page for {route}. List the flights on it.\n{_WANTED}\n\n{page[:40_000]}",
                         tier=gemini.SMART, timeout_ms=40_000)
    if not answer:
        raise ToolError("The language model gave no answer; its limit may be used up for a minute. Try again then.")
    found = re.search(r"\[.*\]", answer, re.S)
    try:
        flights = json.loads(found[0]) if found else []
    except ValueError:
        flights = []
    return [f for f in flights if isinstance(f, dict) and f.get("airline")]


def _price(flight: dict) -> float:
    digits = re.sub(r"[^\d.]", "", str(flight.get("price") or "").replace(",", ""))
    try:
        return float(digits)
    except ValueError:
        return float("inf")


def _in_words(flight: dict) -> str:
    stops = int(flight.get("stops") or 0)
    return (f"{flight['airline']}, {flight.get('departure')} to {flight.get('arrival')}, {flight.get('duration')}, "
            f"{'nonstop' if not stops else '1 stop' if stops == 1 else f'{stops} stops'}, {flight.get('price') or 'price not shown'}")


def flight_finder(parameters: dict, player=None) -> str:
    p = parameters
    start, goal = str(p.get("origin") or "").strip(), str(p.get("destination") or "").strip()
    if not start or not goal or not str(p.get("date") or "").strip():
        raise ToolError("Ask the user where the flight starts, where it goes and on which day.")
    leave = when(str(p["date"]))
    back = when(str(p["return_date"]), leave) if str(p.get("return_date") or "").strip() else None
    if leave < date.today() or (back and back < leave):
        raise ToolError(f"{back if back and back < leave else leave:%d %B %Y} is too early. Ask the user for the right date.")
    people = min(9, max(1, int(p.get("passengers") or 1)))
    cabin = next((name for name in _CABINS if name in str(p.get("cabin") or "").lower()), "economy")
    route = f"{start} to {goal} on {leave:%A %d %B %Y}" + (f", back on {back:%A %d %B %Y}" if back else "")
    if player:
        player.write_log(f"[flights] {route}")

    address, flights, why = _address(start, goal, leave, back, people, cabin), [], ""
    try:
        from actions.browser_control import steer
        text, address = steer(address, lambda page: _search(page, start, goal))
        if re.search(r"(?i)\b(nonstop|\d stops?)\b", text):
            flights = _read(text, route)
        why = "Google Flights showed no flights to this browser"
    except ToolError as exc:
        if "language model" in str(exc):
            raise
        why = f"Google Flights could not be read ({exc})"
    except Exception as exc:                    # the page has changed, or did not load in time
        log.info("Google Flights: %s", exc)
        why = "Google Flights could not be read"
    if not flights:                             # let the user see the page itself, and look around on the web
        from actions.web_search import web_search
        opened = get_platform_adapter().open_url(address).ok
        found = web_search({"query": f"{route} flights {_CABINS[cabin]} price {f'{people} passengers' if people > 1 else ''}".strip()})
        return (f"{why}, so there are no exact times and prices. {'The search is open in the browser of the user. ' if opened else ''}"
                f"From a web search, which may be out of date:\n{found}")
    cheapest = min(flights, key=_price)
    said = f"Flights from {route}:\n" + "\n".join(f"{n}. {_in_words(f)}" for n, f in enumerate(flights, 1))
    if _price(cheapest) < float("inf"):
        said += f"\nThe cheapest is {cheapest['airline']} at {cheapest.get('departure')} for {cheapest['price']}."
    if str(p.get("save")).lower() in ("true", "1", "yes"):
        from actions.file_controller import save_text
        name = re.sub(r"[^\w -]+", "", f"Flights {start} to {goal} {leave}")
        said += "\n" + save_text(folder("desktop") / f"{name}.txt", f"{said}\n\n{address}\n")
    return said


TOOL = {
    "name": "flight_finder",
    "description": "Finds flights with times and prices for a route and a day. It does not book.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "origin": {"type": "STRING", "description": "City or airport"},
            "destination": {"type": "STRING", "description": "City or airport"},
            "date": {"type": "STRING", "description": "Day of the flight"},
            "return_date": {"type": "STRING", "description": "Only for a return flight"},
            "passengers": {"type": "INTEGER"},
            "cabin": {"type": "STRING", "enum": list(_CABINS)},
            "save": {"type": "BOOLEAN", "description": "Also save the list on the desktop"},
        },
        "required": ["origin", "destination", "date"],
    },
    "handler": flight_finder,
}
