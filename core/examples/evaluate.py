"""Example evaluator for `moohopper run`: the Binh and Korn test problem.

Reads {"candidates": [...]} from stdin and prints {"results": [...]} to stdout.
A constraint is satisfied when its value is <= 0.
"""

import json
import sys

results = []
for candidate in json.load(sys.stdin)["candidates"]:
    x = candidate["variables"]["x"]
    y = candidate["variables"]["y"]
    results.append(
        {
            "id": candidate["id"],
            "objectives": {
                "f1": 4 * x**2 + 4 * y**2,
                "f2": (x - 5) ** 2 + (y - 5) ** 2,
            },
            "constraints": {
                "g1": (x - 5) ** 2 + y**2 - 25,
                "g2": 7.7 - (x - 8) ** 2 - (y + 3) ** 2,
            },
        }
    )
json.dump({"results": results}, sys.stdout)
