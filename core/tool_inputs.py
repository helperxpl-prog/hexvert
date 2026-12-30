"""
core/tool_inputs.py — Puts right what a model gets slightly wrong in a tool call.

"Volume Up" instead of volume_up, "30%" where a number belongs, `name` where the
tool says `app_name`: the wish is clear, so the call should not fail on it. What
is not clear is left alone, because many tools understand more than they declare.
"""
from __future__ import annotations

import json
import re
from typing import Any

_NUMBER = re.compile(r"[-+]?\d+(?:[.,]\d+)?")
_YES, _NO = {"true", "yes", "on", "1"}, {"false", "no", "off", "0"}


def _plain(text: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(text).lower())


def _number(value: Any, whole: bool) -> Any:
    if isinstance(value, str):
        found = _NUMBER.fullmatch(value.strip().rstrip("%").strip())
        if not found:
            return value
        value = float(found[0].replace(",", "."))
    if isinstance(value, float) and whole and value == int(value):
        return int(value)
    return value


def _fit_value(value: Any, spec: dict) -> Any:
    kind = str(spec.get("type") or "").upper()
    choices = spec.get("enum")
    if choices and isinstance(value, str) and value not in choices:
        same = [c for c in choices if _plain(c) == _plain(value)]
        return same[0] if len(same) == 1 else value
    if kind in ("INTEGER", "NUMBER") and not isinstance(value, bool):
        return _number(value, kind == "INTEGER")
    if kind == "BOOLEAN" and isinstance(value, str):
        word = value.strip().lower()
        return True if word in _YES else False if word in _NO else value
    if kind in ("ARRAY", "OBJECT") and isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        try:
            value = json.loads(value, strict=False)
        except ValueError:
            return value
    if kind == "ARRAY":
        inner = spec.get("items") or {}
        values = value if isinstance(value, list) else [value]
        return [_fit_value(v, inner) for v in values]
    return value


def fit(parameters: dict, given: dict) -> dict:
    """The inputs as the tool declares them, as far as that is certain."""
    declared = parameters.get("properties") or {}
    if not declared:
        return dict(given)
    result = {}
    by_plain = {_plain(name): name for name in declared}
    for name, value in given.items():
        if name not in declared:
            real = by_plain.get(_plain(name))
            name = real if real and real not in given else name
        result[name] = value
    lacking = [n for n in parameters.get("required") or [] if result.get(n) in (None, "", [])]
    strange = [n for n in result if n not in declared]
    if len(lacking) == len(strange) == 1:           # one is missing and one is unknown: they are the same
        result[lacking[0]] = result.pop(strange[0])
    return {n: _fit_value(v, declared[n]) if n in declared and v is not None else v for n, v in result.items()}
