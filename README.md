# todo-board

A visual to-do board for ongoing projects, grouped by workspace. It shows each project's next step, estimated completion, where your time and Claude Code tokens go, and how much of your Claude plan limits is used.

It runs on your own computer (127.0.0.1), makes no outside requests, and needs nothing but Python 3.11 or later on macOS or Linux.

## Set up

1. Copy the samples. Git ignores your copies, so your list never gets committed:

       cp config.example.json config.json
       cp todo.example.json todo.json

2. In `config.json`, name your workspaces and the folder each one lives in.
3. Start it with `python3 server.py --open`. On a Mac, `./install.sh` runs it at every login instead (`./install.sh --remove` undoes that).

Restart the board after changing `config.json` or any `.py` file. On a Mac, run `./install.sh` again.

## Settings (`config.json`)

| Key | What it does |
|---|---|
| `name` | Workspace name. Use 1 to 6 workspaces; each gets a section on the board even when empty. "Other" is added for you |
| `folder` | Its root folder, used to match Claude Code sessions. Leave it out to skip time and tokens |
| `colors` | Optional: `[light, main, deep]`. Built in for the first three, which are tested for colour-blind readers; needed from the fourth on |
| `share` | Optional view-only access from other devices. See below |
| `billing` | Optional `true`: projects in this workspace are marked Billable or Non-billable, with client and billed hours (set by `log_estimate.py --billing/--client/--billed-hours` or the Edit dialog) |

## View it from other devices

Off by default. It opens a second, view-only door for devices on your own network, behind a password. Editing still works only on the computer running the board.

1. Add this to `config.json`, using this computer's address and network:

       "share": {"address": "192.168.1.20", "network": "192.168.1.0/24"}

2. Restart the board, then run `python3 set_password.py`. Nothing opens until a password is set.
3. On another device, open `http://192.168.1.20:8787`.

Five wrong passwords make a device wait 5 minutes. Signing in lasts 7 days or until the board restarts, and changing the password signs everyone out. The connection is plain HTTP, so use a password you use nowhere else, stay on a network you trust, and never forward the port to the internet.

To turn it off, remove `share` and restart.

## Files

| File | Purpose |
|---|---|
| `index.html` | The page: plain HTML, CSS and JavaScript |
| `server.py` | Local server and saving |
| `config.py` | Reads `config.json` |
| `share.py`, `set_password.py` | View-only access from other devices |
| `usage.py` | Counts time and tokens per workspace |
| `log_estimate.py`, `log_limits.py` | Commands that let Claude update the board |
| `tests/` | `python3 -m unittest discover tests` |

Kept on your computer and ignored by git: `config.json`, `todo.json`, `todo.backup.json` (the version before the last save), `limits.json` and `password.json` (a salted hash).

## Data (`todo.json`)

Edit on the page or in the file; an open page shows file changes within 3 seconds. The first open step in a project is its next step.

- Project: `id`, `name`, `workspace`, `status` (active, waiting, paused, done), `note`, `source`, `steps`, `estimates` (a list of `{at, percent}`; the last is current), `sessions`. In a billing workspace also `billing` (billable, non-billable), `client`, `billedHours`, `billedAt`.
- Step: `id` (unique), `text`, `done`, and optionally `due` (YYYY-MM-DD), `doneOn`, `suggested` (true when Claude proposed it).
- Never put passwords, keys or tokens in it.

## Where the time goes (the sphere)

`usage.py` reads Claude Code's session logs in `~/.claude/projects` for the last 30 days. It uses only event types, timestamps, token counts, model names, and the names of agents and skills used, never message text, and stores nothing.

- **Your time:** the gap before each message you send, up to 10 minutes each. Side-by-side sessions don't count the same minute twice.
- **Claude's time:** gaps between Claude's own events, also up to 10 minutes each.
- **Claude's tokens:** new input, cache writes and output. Cached text that was read again is left out.
- **Blend:** your time 30%, Claude's time 20%, tokens 20%, open steps 15%, all steps 15%. Change `WEIGHTS` in `index.html` to adjust it.

The log format isn't a published interface, so a Claude Code update could change it.


## Where the model work goes (the second sphere)

The same kind of sphere, split by model instead of workspace. Each Claude model and version is counted from its replies. Calls Claude made to other models are counted too: MCP tools for Ollama and any remote model services you list in `config.json` (`"remoteModels": {"server-name": "Label"}`), and `mflux-generate*`, `acestep-generate`, `ollama run` and Ollama HTTP calls started from Claude's shell (the program name and its `--model` only). The blend is calls 40%, time 40%, tokens 20%; only Claude reports tokens. Use of local models outside Claude isn't counted.

## Working orbs

A small orbiting dot-orb replaces a workspace's colour square while Claude has been active there in the last 90 seconds, and appears on a project's card while one of its linked Claude sessions is active (`usage.py` reports sessions active in the last 10 minutes). It is the "working" state of [Thinking orbs](https://libraries.dev/orbs) by Jakub Antalik, ported from React to plain canvas and slowed down. MIT License, Copyright (c) 2026 Jakub Antalik. With reduced motion turned on, it shows a still frame.

A soft light also rides each dashboard panel's edge, after [Border beam](https://libraries.dev) by Jakub Antalik (MIT). Both stop when reduced motion is on.

## Keeping it current with Claude

Claude can log progress for you. Add something like this to `~/.claude/CLAUDE.md`, with your own path:

    When I mention a stopping point, estimate the completion percentage of this session's goal and of the whole project, then log both:
    python3 /path/to/todo-board/log_estimate.py --workspace <name> --project "<name>" --project-percent <0-100> --session "<short title>" --session-percent <0-100> --note "<where it stopped>"
    Use --list to find the project name, and --new only if it isn't listed.

The limits gauge shows the last saved reading (agent and skill counts below it are live), because the Claude desktop app gives plan limits only to a Claude session. In the app, ask Claude to run `get_usage` and pass its `windows` list on:

    python3 log_limits.py '[{"label": "5-hour limit", "percentUsed": 1, "resetsAt": "2026-01-05T15:00:00Z"}]'

## License

MIT. See `LICENSE`.
