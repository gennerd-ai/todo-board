"""Save a reading of the Claude plan limits for the board's gauge.

    python3 log_limits.py '<the "windows" list from get_usage, as JSON>'

Each item needs: label, percentUsed, resetsAt.
"""
import json, os, sys, tempfile
from datetime import datetime, timezone

import usage

try:
    rows = json.loads(sys.argv[1])
    windows = [{"label": str(w["label"])[:40], "percentUsed": float(w["percentUsed"]), "resetsAt": w["resetsAt"]} for w in rows]
    assert windows and all(0 <= w["percentUsed"] <= 100 and usage._stamp(w["resetsAt"]) for w in windows)
except (IndexError, ValueError, KeyError, TypeError, AttributeError, AssertionError):
    sys.exit(__doc__)
fd, tmp = tempfile.mkstemp(dir=usage.LIMITS.parent, prefix=".todo-")
with os.fdopen(fd, "w") as f:
    json.dump({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "windows": windows}, f, indent=2)
os.replace(tmp, usage.LIMITS)
print("Saved", ", ".join(f"{w['label']} {w['percentUsed']:g}%" for w in windows))
