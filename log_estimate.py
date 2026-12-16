"""Record estimated completion for a project and a Claude session on the board.

Shows project names from the given workspace only, and nothing else from the list.
"""
import argparse, json, os, uuid
from datetime import datetime
import config, server


def percent(s):
    n = int(s.rstrip("%"))
    if not 0 <= n <= 100:
        raise argparse.ArgumentTypeError("must be 0 to 100")
    return n


ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--workspace", "--area", dest="workspace", required=True,   # --area: older sessions
                choices=config.NAMES + ["Other"])
ap.add_argument("--list", action="store_true", help="list this workspace's projects and stop")
ap.add_argument("--project", help="project name as on the board, or a distinct part of it")
ap.add_argument("--new", action="store_true", help="add the project if it isn't on the board")
ap.add_argument("--project-percent", type=percent, help="how complete the whole project is")
ap.add_argument("--session", help="short title for this session's work")
ap.add_argument("--session-percent", type=percent, help="how complete this session's own goal is")
ap.add_argument("--session-id", default=os.environ.get("CLAUDE_CODE_SESSION_ID"),
                help="defaults to the current Claude Code session")
ap.add_argument("--note", default="", help="one line: where it stopped")
ap.add_argument("--billing", choices=["billable", "non-billable"],
                help="billable or not; only in workspaces with \"billing\": true in config.json")
ap.add_argument("--client", help="client name for a billable project (no addresses or contact details)")
ap.add_argument("--billed-hours", type=float, help="the project's total billed hours so far")
a = ap.parse_args()
if (a.billing or a.client or a.billed_hours is not None) and a.workspace not in config.BILLING:
    ap.error(a.workspace + " doesn't track billing")
if a.billed_hours is not None and not 0 <= a.billed_hours < 100000:
    ap.error("--billed-hours must be 0 or more")

with server.lock():
    doc = json.loads(server.read()[0])
    mine = [p for p in doc["projects"] if p.get("workspace") == a.workspace]
    names = "Projects in " + a.workspace + ": " + (", ".join(p["name"] for p in mine) or "none")
    if a.list:
        print(names)
        raise SystemExit
    billing = a.billing or a.client or a.billed_hours is not None
    if not a.project or (a.project_percent is None and a.session_percent is None and not billing):
        ap.error("give --project and at least one percentage (or a billing change)")
    if a.session_percent is not None and not (a.session and a.session_id):
        ap.error("--session-percent needs --session (and --session-id outside Claude Code)")
    want = a.project.strip().lower()
    hits = ([p for p in mine if want in (p["name"].lower(), p["id"].lower())]
            or [p for p in mine if want and want in p["name"].lower()])
    if len(hits) == 1:
        project = hits[0]
    elif not hits and a.new and want:
        project = {"id": uuid.uuid4().hex[:8], "name": a.project.strip(), "workspace": a.workspace,
                   "status": "active", "note": "", "steps": []}
        doc["projects"].append(project)
    else:
        ap.error(("more than one project matches. " if hits else "no project matches (--new adds it). ") + names)
    at = datetime.now().strftime("%Y-%m-%d %H:%M")
    if a.billing:
        project["billing"] = a.billing
        if a.billing == "non-billable":
            project.pop("client", None)
    if a.client:
        project["client"] = a.client.strip()[:60]
    if a.billed_hours is not None:
        project["billedHours"] = round(a.billed_hours, 2)
        project["billedAt"] = at
    if a.project_percent is not None:
        project.setdefault("estimates", []).append({"at": at, "percent": a.project_percent})
    if a.session_percent is not None:
        sessions = project.setdefault("sessions", [])
        s = next((s for s in sessions if s["id"] == a.session_id), None)
        if s is None:
            s = {"id": a.session_id, "estimates": []}
            sessions.append(s)
        s["name"] = a.session.strip()[:80]
        s["note"] = a.note.strip()[:200]
        s["estimates"].append({"at": at, "percent": a.session_percent})
    server.write(doc)
print("Logged on the board: " + project["name"]
      + (f", project {a.project_percent}%" if a.project_percent is not None else "")
      + (f", session {a.session_percent}%" if a.session_percent is not None else "")
      + (f", {project['billing']}" if a.billing else "")
      + (f", {project['billedHours']} h billed" if a.billed_hours is not None else ""))
