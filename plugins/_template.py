"""
Start here to give Hexvert a new tool.

Copy this file to a name without the underscore, change the three parts below
and restart Hexvert. Settings, Plugins lists it and says so if something is wrong.
"""
from core.tool_host import ToolError

# 1. What the assistant reads to decide when to use the tool.
PLUGIN = {
    "name": "roll_dice",
    "description": "Rolls dice and says the total. Use it when the user asks for a dice roll.",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "count": {"type": "INTEGER", "description": "How many dice, 1 if not said"},
            "sides": {"type": "INTEGER", "description": "Sides on each die, 6 if not said"},
        },
        "required": [],
    },
}


# 2. What it does. Add `player` as a second argument if you need the window,
#    for example player.write_log("SYS: ...").
def run(parameters: dict) -> str:
    import random

    count, sides = int(parameters.get("count") or 1), int(parameters.get("sides") or 6)
    if not (1 <= count <= 100 and sides >= 2):
        # 3. Raise ToolError when it cannot be done, and say why.
        raise ToolError("Roll between 1 and 100 dice with at least 2 sides.")
    rolls = [random.randint(1, sides) for _ in range(count)]
    return f"Rolled {', '.join(map(str, rolls))}. Total {sum(rolls)}."
