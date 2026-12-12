"""Workspaces shown on the board, from config.json (or config.example.json until you make one)."""
import json, re
from pathlib import Path

HERE = Path(__file__).resolve().parent
# light, main, deep: easy to tell apart, including for colour-blind readers. Give your own for a 4th workspace onwards.
COLORS = [["#ff86d2", "#d846bc", "#7c3df0"], ["#ffd75e", "#f08a1c", "#f2453d"], ["#4ff0d0", "#1fa3cf", "#3a5cff"]]
OTHER = {"name": "Other", "colors": ["#d5ddea", "#7d8ba3", "#56607a"], "folder": None}   # projects with no known workspace


def parse(raw):
    rows, out = raw.get("workspaces"), []
    if not isinstance(rows, list) or not 1 <= len(rows) <= 6:
        raise ValueError("list 1 to 6 workspaces")
    for i, w in enumerate(rows):
        name, colors = w.get("name"), w.get("colors") or (COLORS[i] if i < len(COLORS) else None)
        if not isinstance(name, str) or not name.strip() or name == "Other" or name in [o["name"] for o in out]:
            raise ValueError(f"workspace {i + 1} needs its own name (\"Other\" is taken)")
        if not (isinstance(colors, list) and len(colors) == 3
                and all(isinstance(c, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in colors)):
            raise ValueError(f"{name} needs \"colors\": three values like #1fa3cf (light, main, deep)")
        out.append({"name": name, "colors": colors, "folder": w.get("folder")})
    return out


def load():
    path = HERE / "config.json"
    if not path.exists():
        path = HERE / "config.example.json"
    try:
        return parse(json.loads(path.read_text()))
    except (ValueError, AttributeError) as e:
        raise SystemExit(f"{path.name}: {e}")


WORKSPACES = load()
NAMES = [w["name"] for w in WORKSPACES]
