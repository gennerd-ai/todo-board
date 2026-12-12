#!/bin/zsh
# macOS: run the board in the background from login. Run again after moving this folder. Undo with: ./install.sh --remove
set -e
HERE="${0:A:h}" LABEL="${TODO_BOARD_LABEL:-local.todo-board}"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
if [[ "$1" == "--remove" ]]; then rm -f "$PLIST"; echo "Removed. Your data is still in $HERE"; exit; fi
mkdir -p "${PLIST:h}"
PY3="$(command -v python3)"   # the general command, so a Python upgrade doesn't break it
"$PY3" - "$PLIST" "$LABEL" "$HERE" "$PY3" <<'PY'
import plistlib, sys
path, label, here, python = sys.argv[1:]
with open(path, "wb") as f:
    plistlib.dump({"Label": label, "ProgramArguments": [python, here + "/server.py"], "WorkingDirectory": here,
                   "RunAtLoad": True, "KeepAlive": {"SuccessfulExit": False}}, f)
PY
sleep 1
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Running at http://127.0.0.1:8787/ and at every login."
