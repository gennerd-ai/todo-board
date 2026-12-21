"""Time, tokens, agents, skills and model calls, counted from Claude Code's own session logs on this Mac.

Reads only event types, timestamps, token counts, model names, and the names of agents and skills used.
To count calls to local models it looks at which program a shell command starts and its --model name.
Message text and commands are never kept, returned or stored.
"""
import json, re, threading, time
from datetime import datetime
from pathlib import Path

import config

LOGS = Path.home() / ".claude" / "projects"
# Claude Code names each log folder after the project's path, with every other character turned into "-".
FOLDERS = [(re.sub(r"[^A-Za-z0-9]", "-", str(Path(w["folder"]).expanduser())), w["name"])
           for w in config.WORKSPACES if w["folder"]]
LIMITS = Path(__file__).resolve().parent / "limits.json"
DAYS = 30
PAUSE = 600      # a gap longer than 10 minutes counts as 10: you stepped away
FIRST = 60       # time allowed for the first message of a session

_lock = threading.Lock()
_files = {}      # path -> [bytes read, time of the previous event]
_seen = set()    # event ids, so copied (forked or resumed) sessions count once
_time = []       # (when, workspace, "you" | "claude", seconds)
_tokens = {}     # message id -> (when, workspace, new tokens)
_agent_msgs = set()   # ids of messages written by agents
_calls = {}      # tool call id -> (when, "agents" | "skills", name)
_replies = {}    # Claude message id -> [when, model, seconds spent writing it]
_reply_lines = set()   # event ids already timed, so copied sessions count once
_active = {}     # session id -> time of its latest event, agents included (for the "working" orbs)
_local = {}      # tool call id -> [when, model, family, seconds until the answer came back]

# Calls to models outside Claude: MCP tools by name, and programs started from the shell.
START = r"(?:^|[;&|(\n]\s*|\$\(\s*)(?:\S*/)?"
SHELL = [(re.compile(START + r"(mflux-generate[\w.-]*)\b([^\n;&|]*)"), lambda m: "FLUX " + (re.search(r"--model\s+([\w.:/-]+)", m[2]) or [0, m[1].replace("mflux-generate", "").strip("-") or "(default)"])[1]),
         (re.compile(START + r"acestep-generate\b"), lambda m: "ACE-Step"),
         (re.compile(START + r"ollama\s+run\s+([\w.:/-]+)"), lambda m: "Ollama " + m[1]),
         (re.compile(r"(?:localhost|127\.0\.0\.1):11434/(?:api/(?:chat|generate|embed\w*)|v1/\w+)[^\n]*?\"model\"\s*:\s*\"([\w.:/-]+)\""), lambda m: "Ollama " + m[1])]


def _claude_name(model):
    """claude-opus-5-5 -> Opus 5.5"""
    words = [w for w in model.split("-")[1:] if not (w.isdigit() and len(w) == 8)]
    names, numbers = [w.title() for w in words if not w.isdigit()], [w for w in words if w.isdigit()]
    return " ".join(names + [".".join(numbers)]).strip() or model


def _models_in(block):
    name, given = block.get("name") or "", block.get("input") or {}
    server = name.split("__")[1] if name.startswith("mcp__") and name.count("__") >= 2 else None
    if server in config.REMOTE:
        return [(config.REMOTE[server], "remote")]
    if name in ("mcp__ollama__ollama_chat", "mcp__ollama__ollama_generate", "mcp__ollama__ollama_embed"):
        return [("Ollama " + str(given.get("model") or "default")[:40], "local")]
    if name == "Bash":
        cmd = str(given.get("command") or "")
        return [(label(m)[:40], "local") for pat, label in SHELL for m in pat.finditer(cmd) if not label(m).split(" ", 1)[-1].startswith("-")]
    return []


def _stamp(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _workspace(name):
    hits = [(len(f), ws) for f, ws in FOLDERS if name == f or name.startswith(f + "-")]
    return max(hits)[1] if hits else None


def _event(e, ws, state, side):
    kind, msg = e.get("type"), e.get("message")
    if kind not in ("user", "assistant") or not isinstance(msg, dict) or "timestamp" not in e:
        return
    when = _stamp(e["timestamp"])
    if e.get("sessionId"):
        _active[e["sessionId"]] = max(_active.get(e["sessionId"], 0), when)
    gap = min(PAUSE, max(0, when - state[2])) if state[2] else 0   # time since the last line of this log, whoever wrote it
    state[2] = when
    if kind == "user" and isinstance(msg.get("content"), list):   # when a local model's answer came back
        done = {b.get("tool_use_id") for b in msg["content"] if isinstance(b, dict) and b.get("type") == "tool_result"}
        for call in _local.values():
            if call[4] in done and not call[3]:
                call[3] = max(0, when - call[0])
    if kind == "assistant":   # one message spans several lines that repeat its usage, so keep the largest
        u = msg.get("usage") or {}
        n = sum(u.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "output_tokens"))
        key = msg.get("id") or e.get("uuid")
        if key not in _tokens or n > _tokens[key][2]:
            _tokens[key] = (_tokens[key][0] if key in _tokens else when, ws, n)
        model = msg.get("model") or ""
        if model.startswith("claude"):
            reply = _replies.setdefault(key, [when, _claude_name(model), 0])
            if e.get("uuid") not in _reply_lines:
                _reply_lines.add(e.get("uuid"))
                reply[2] += gap
        if side or e.get("isSidechain"):
            _agent_msgs.add(key)
        for b in msg.get("content") if isinstance(msg.get("content"), list) else ():
            if isinstance(b, dict) and b.get("type") == "tool_use":
                for k, (label, family) in enumerate(_models_in(b)):
                    _local.setdefault(f"{b.get('id')}/{k}", [when, label, family, 0, b.get("id")])
            if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task", "Skill"):
                what, given = ("skills", "skill") if b["name"] == "Skill" else ("agents", "subagent_type")
                name = (b.get("input") or {}).get(given) or ("general-purpose" if what == "agents" else "unnamed")
                _calls.setdefault(b.get("id"), (when, what, str(name)[:60]))
    if side or e.get("isSidechain"):   # helpers run alongside the session: count their tokens, not their time
        return
    prev, state[1] = state[1], when
    if e.get("uuid") in _seen:
        return
    _seen.add(e.get("uuid"))
    you = kind == "user" and not e.get("isMeta") and (e.get("origin") or {}).get("kind") == "human"
    gap = FIRST if prev is None else min(PAUSE, max(0, when - prev))
    if you or prev is not None:
        _time.append((when, ws, "you" if you else "claude", gap))


def _scan():
    for folder in LOGS.iterdir() if LOGS.is_dir() else ():
        ws = _workspace(folder.name)
        if not ws:
            continue
        for path in folder.rglob("*.jsonl"):
            state = _files.setdefault(path, [0, None, None])
            try:
                if path.stat().st_size <= state[0]:
                    continue
                with open(path, "rb") as f:
                    f.seek(state[0])
                    data = f.read()
            except OSError:
                continue
            data = data[:data.rfind(b"\n") + 1]   # leave a half-written last line for next time
            state[0] += len(data)
            for line in data.splitlines():
                try:
                    _event(json.loads(line), ws, state, "subagents" in path.parts)
                except (ValueError, AttributeError, TypeError):
                    continue


def summary():
    with _lock:
        _scan()
        start = time.time() - DAYS * 86400
        out = {w: {"you": 0, "claude": 0, "tokens": 0, "last": 0} for w in config.NAMES}
        first = None
        busy = 0
        for when, ws, who, secs in sorted(_time):
            if who == "you":   # you can only be in one place: side-by-side sessions don't count the same minute twice
                secs, busy = min(secs, max(0, when - busy)), max(busy, when)
            if when >= start:
                out[ws][who] += secs
                out[ws]["last"] = max(out[ws]["last"], when)
                first = when if first is None else min(first, when)
        for when, ws, n in _tokens.values():
            if when >= start:
                out[ws]["tokens"] += n
        helpers = {"agents": {}, "skills": {}}
        for when, what, name in _calls.values():
            if when >= start:
                helpers[what][name] = helpers[what].get(name, 0) + 1
        models = {}
        for key, (when, name, secs) in _replies.items():
            if when >= start:
                m = models.setdefault(name, {"name": name, "family": "claude", "calls": 0, "secs": 0, "tokens": 0})
                m["calls"] += 1; m["secs"] += secs; m["tokens"] += _tokens.get(key, (0, 0, 0))[2]
        for when, name, family, secs, _ in _local.values():
            if when >= start:
                m = models.setdefault(name, {"name": name, "family": family, "calls": 0, "secs": 0, "tokens": 0})
                m["calls"] += 1; m["secs"] += secs
        helpers["agentTokens"] = sum(_tokens[k][2] for k in _agent_msgs if _tokens[k][0] >= start)
        try:
            limits = json.loads(LIMITS.read_text())
            read_at = _stamp(limits["at"])
            limits["tokensSince"] = sum(n for when, _, n in _tokens.values() if when > read_at)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            limits = None
        now = time.time()
        active = {sid: last for sid, last in _active.items() if now - last < 600}   # sessions busy in the last 10 minutes
        return {"days": DAYS, "first": first, "active": active, "workspaces": out, "helpers": helpers, "limits": limits,
                "models": sorted(models.values(), key=lambda m: (["claude", "local", "remote"].index(m["family"]), -m["calls"]))}


if __name__ == "__main__":
    print(json.dumps(summary(), indent=2))
