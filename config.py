"""Workspaces shown on the board, from config.json (or config.example.json until you make one)."""
import ipaddress, json, re
from pathlib import Path

HERE = Path(__file__).resolve().parent
# light, main, deep: easy to tell apart, including for colour-blind readers. Give your own for a 4th workspace onwards.
COLORS = [["#ff7a52", "#cf2410", "#7d1004"], ["#ffa836", "#ff8a0a", "#c24400"], ["#86c5fa", "#4a94d4", "#1c5488"]]   # ember, amber, blue steel
OTHER = {"name": "Other", "colors": ["#b5aca1", "#766e65", "#443f3a"], "folder": None, "billing": False}   # projects with no known workspace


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
        if not isinstance(w.get("billing", False), bool):
            raise ValueError(f"{name}: \"billing\" is true or false")
        out.append({"name": name, "colors": colors, "folder": w.get("folder"), "billing": w.get("billing", False)})
    return out


def parse_share(raw):
    """Optional view-only access: {"address": this computer's address, "network": who may connect}."""
    s = raw.get("share")
    if s is None:
        return None
    try:
        address, network = ipaddress.ip_address(s["address"]), ipaddress.ip_network(s["network"])
    except (KeyError, TypeError, ValueError):
        raise ValueError('share needs "address" (like 192.168.1.20) and "network" (like 192.168.1.0/24)')
    if address not in network or not network.is_private or network.version != 4:
        raise ValueError("share only works on a private network that includes this computer's address")
    return {"address": str(address), "network": str(network)}


def parse_remote(raw):
    """MCP servers that reach a model somewhere else, counted on the model sphere: {"server name": "Label"}."""
    r = raw.get("remoteModels") or {}
    if not isinstance(r, dict) or not all(isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[\w-]+", k) for k, v in r.items()):
        raise ValueError('"remoteModels" must map MCP server names to labels')
    return {k: v[:40] for k, v in r.items()}


def load():
    path = HERE / "config.json"
    if not path.exists():
        path = HERE / "config.example.json"
    try:
        raw = json.loads(path.read_text())
        return parse(raw), parse_share(raw), parse_remote(raw)
    except (ValueError, AttributeError) as e:
        raise SystemExit(f"{path.name}: {e}")


WORKSPACES, SHARE, REMOTE = load()
NAMES = [w["name"] for w in WORKSPACES]
BILLING = [w["name"] for w in WORKSPACES if w["billing"]]   # workspaces whose projects are billable or not
