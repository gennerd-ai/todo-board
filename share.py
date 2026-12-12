"""View-only access for other devices on your network, behind a password. Off unless config.json has "share".

Nothing can be changed through this door: it only answers reads, and only after signing in.
"""
import hashlib, hmac, ipaddress, json, os, secrets, threading, time
from http.server import ThreadingHTTPServer
from urllib.parse import parse_qs

import config

PASSWORD = config.HERE / "password.json"   # a salted hash, never the password itself
STAY = 7 * 86400      # seconds before signing in again
TRIES, WAIT = 5, 300  # wrong passwords allowed from one device, then seconds to wait

_lock = threading.Lock()
_sessions = {}        # hash of the cookie -> (expires, password stamp)
_wrong = {}           # device -> [wrong tries, time of the last one]

LOGIN = """<!DOCTYPE html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Sign in to the to-do board</title><style>:root{color-scheme:dark}body{margin:0;min-height:100vh;display:grid;place-items:center;background:radial-gradient(#ffffff0b 1px,#0000 1.3px) 0 0/7px 7px,#050505;color:#f5f2ed;font:16px/1.45 system-ui,"Roboto","Helvetica Neue",sans-serif}
form{--cut:polygon(0 18px,18px 0,calc(100% - 18px) 0,100% 18px,100% calc(100% - 18px),calc(100% - 18px) 100%,18px 100%,0 calc(100% - 18px));position:relative;isolation:isolate;width:min(340px,calc(100vw - 32px));box-sizing:border-box;display:grid;gap:14px;padding:28px}
form::before,form::after{content:"";position:absolute;inset:0;z-index:-2;clip-path:var(--cut);background:radial-gradient(150px 70px at 100% 100%,#ffa030,#ff7a0a 38%,#0000),linear-gradient(120deg,#a3b7c9,#33404c 14%,#50626f 38%,#1c242c 58%,#8298aa)}form::after{inset:1.5px;z-index:-1;background:linear-gradient(155deg,#1d2731,#10161d 40%,#090c10)}
h1{font-size:22px;margin:0;font-stretch:expanded}label{display:grid;gap:6px;font-size:14px}input,button{font:inherit;min-height:44px;border-radius:6px;padding:6px 14px;box-sizing:border-box;width:100%}
input{background:#090807;color:inherit;border:1px solid #41505e}button{font-weight:600;cursor:pointer;color:#ffc069;border:1px solid #ff9014;background:linear-gradient(#2e1c08,#150c03);box-shadow:inset 0 0 12px #ff9a1f38,0 0 14px #ff8a1a4d}p{margin:0;color:#ff7a68}:focus-visible{outline:3px solid #ff9014;outline-offset:2px}</style>
<form method="post" action="/login"><h1>To-do board</h1><label>Password<input name="password" type="password" autocomplete="current-password" required autofocus></label><!--MESSAGE--><button>Sign in</button></form></html>"""


def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1).hex()


def save_password(password):
    salt = secrets.token_bytes(16)
    tmp = PASSWORD.with_name(".todo-password")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"salt": salt.hex(), "hash": _hash(password, salt)}, f)
    os.replace(tmp, PASSWORD)


def _saved():
    try:
        d = json.loads(PASSWORD.read_text())
        return bytes.fromhex(d["salt"]), d["hash"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def make_handler(base, page, share):
    net = ipaddress.ip_network(share["network"])

    class Shared(base):
        timeout = 20

        def local(self):
            """Only devices on the chosen network, and only by the board's own address."""
            if (ipaddress.ip_address(self.client_address[0]) in net
                    and self.headers.get("Host") == f"{share['address']}:{self.server.server_port}"):
                return True
            self.send(403)
            return False

        def cookie(self):
            for part in self.headers.get("Cookie", "").split(";"):
                name, _, value = part.strip().partition("=")
                if name == "board":
                    return hashlib.sha256(value.encode()).hexdigest()

        def signed_in(self):
            saved = _saved()
            with _lock:
                expires, stamp = _sessions.get(self.cookie(), (0, None))
            return bool(saved) and expires > time.time() and stamp == saved[1]   # a new password signs everyone out

        def go(self, path, cookie=None):
            self.send_response(303)
            self.send_header("Location", path)
            self.send_header("Content-Length", "0")
            self.send_header("Cache-Control", "no-store")
            if cookie is not None:
                self.send_header("Set-Cookie", f"board={cookie}; HttpOnly; SameSite=Strict; Path=/; Max-Age={STAY if cookie else 0}")
            self.end_headers()

        def login(self, code=200, message=""):
            html = LOGIN.replace("<!--MESSAGE-->", f'<p role="alert">{message}</p>' if message else "")
            self.send(code, html.encode(), "text/html")

        def do_GET(self):
            if not self.local():
                return
            if self.path == "/login":
                return self.login()
            if not self.signed_in():
                return self.go("/login") if self.path == "/" else self.send(401)
            if self.path == "/":
                return self.send(200, page(view=True), "text/html")
            super().do_GET()

        def do_PUT(self):
            if self.local():
                self.send(403)

        def do_POST(self):
            if not self.local():
                return
            if self.path == "/logout":
                with _lock:
                    _sessions.pop(self.cookie(), None)
                return self.go("/login", "")
            if self.path != "/login":
                return self.send(404)
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size < 2000:
                    return self.send(413)
                given = parse_qs(self.rfile.read(size).decode()).get("password", [""])[0]
            except ValueError:
                return self.send(400)
            who, now, saved = self.client_address[0], time.time(), _saved()
            with _lock:   # one check at a time, so guesses can't be rushed through side by side
                count, last = _wrong.get(who, (0, 0))
                if now - last > WAIT:
                    count = 0
                if count >= TRIES:
                    return self.login(429, "Too many wrong passwords. Wait 5 minutes, then try again.")
                if not saved or not hmac.compare_digest(_hash(given, saved[0]), saved[1]):
                    _wrong[who] = (count + 1, now)
                    return self.login(401, "That password isn't right.")
                _wrong.pop(who, None)
                for old in [k for k, (expires, _) in _sessions.items() if expires < now]:
                    del _sessions[old]
                token = secrets.token_urlsafe(32)
                _sessions[hashlib.sha256(token.encode()).hexdigest()] = (now + STAY, saved[1])
            self.go("/", token)

    return Shared


def run(base, page, port):
    """Open the view-only door once a password is set and the network is up. Keeps trying, so login order doesn't matter."""
    share = config.SHARE
    if not share:
        return

    def wait():
        while True:
            if _saved():
                try:
                    srv = ThreadingHTTPServer((share["address"], port), make_handler(base, page, share))
                    print(f"View only, with password: http://{share['address']}:{port}/", flush=True)
                    srv.serve_forever()
                except OSError:
                    pass   # this computer doesn't have that address right now
            time.sleep(5)
    threading.Thread(target=wait, daemon=True).start()
