"""Local to-do board. Standard library only. Editing works on this computer only (127.0.0.1); see share.py for view-only access."""
import argparse, contextlib, fcntl, hashlib, json, os, shutil, tempfile, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import config, share, usage

HERE = Path(__file__).resolve().parent
DATA = HERE / "todo.json"
BACKUP = HERE / "todo.backup.json"   # the version before the last save from the page
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
       "connect-src 'self'; img-src data:; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


@contextlib.contextmanager
def lock():
    """One writer at a time, across the server and log_estimate.py."""
    with open(HERE / ".todo-lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def read():
    raw = DATA.read_bytes() if DATA.exists() else b'{"projects": []}'
    return raw, hashlib.sha256(raw).hexdigest()


def valid(doc):
    return (isinstance(doc, dict) and isinstance(doc.get("projects"), list) and all(
        isinstance(p, dict) and isinstance(p.get("id"), str) and isinstance(p.get("name"), str)
        and isinstance(p.get("steps"), list)
        and all(isinstance(t, dict) and isinstance(t.get("id"), str) and isinstance(t.get("text"), str)
                for t in p["steps"])
        for p in doc["projects"]))


def write(doc):
    raw = (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode()
    if DATA.exists():
        shutil.copy2(DATA, BACKUP)
    fd, tmp = tempfile.mkstemp(dir=HERE, prefix=".todo-")   # created readable by the owner only
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.replace(tmp, DATA)
    return hashlib.sha256(raw).hexdigest()


def page(view=False):
    """index.html with the workspaces filled in. "<" is escaped so a name can't end the script."""
    rows = [{"name": w["name"], "colors": w["colors"], "billing": w["billing"]} for w in config.WORKSPACES + [config.OTHER]]
    return (HERE / "index.html").read_text().replace(
        "/*WORKSPACES*/[]", json.dumps(rows).replace("<", "\\u003c"), 1).replace(
        "/*VIEW*/false", "true" if view else "false", 1).encode()


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body=b"", kind="application/json", rev=None):
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        if rev:
            self.send_header("X-Rev", rev)
        self.end_headers()
        self.wfile.write(body)

    def local(self):
        """Refuse other websites that try to reach the board through the browser."""
        port = self.server.server_port
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self.send(403)
        return False

    def do_GET(self):
        if not self.local():
            return
        if self.path == "/":
            self.send(200, page(), "text/html")
        elif self.path == "/data":
            raw, rev = read()
            self.send(200, raw, rev=rev)
        elif self.path == "/usage":
            self.send(200, json.dumps(usage.summary()).encode())
        else:
            self.send(404)

    def do_PUT(self):
        if not self.local():
            return
        if self.path != "/data" or not self.headers.get("X-Rev"):
            return self.send(400)
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size < 5_000_000:
                return self.send(413)
            doc = json.loads(self.rfile.read(size))
        except ValueError:
            return self.send(400)
        if not valid(doc):
            return self.send(400)
        with lock():
            if read()[1] != self.headers["X-Rev"]:
                return self.send(409)   # the file changed since the page read it
            self.send(200, rev=write(doc))

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--open", action="store_true", help="open the board in the browser")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.port}/"
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    except OSError:
        print(f"Port {a.port} is in use, so the board is probably already running: {url}")
        if a.open:
            webbrowser.open(url)
        raise SystemExit(0)
    share.run(Handler, page, a.port)
    print(f"To-do board: {url}  (Ctrl+C to stop)", flush=True)
    if a.open:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
