"""Run with: python3 -m unittest discover tests    (uses temporary files, never your list)"""
import http.client, json, sys, tempfile, threading, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config, server, share, usage


class Board(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "index.html").write_text((server.HERE / "index.html").read_text())
        example = (server.HERE / "todo.example.json").read_text()
        for mod, name, value in [(server, "HERE", self.dir), (server, "DATA", self.dir / "todo.json"),
                                 (server, "BACKUP", self.dir / "todo.backup.json"), (usage, "LOGS", self.dir / "logs"),
                                 (usage, "LIMITS", self.dir / "limits.json"), (usage, "FOLDERS", [("-me-A", config.NAMES[0]), ("-me-A-b", config.NAMES[1])])]:
            self.addCleanup(setattr, mod, name, getattr(mod, name))
            setattr(mod, name, value)
        for store in (usage._files, usage._seen, usage._time, usage._tokens, usage._agent_msgs, usage._calls, usage._replies, usage._reply_lines, usage._local):
            store.clear()
        server.DATA.write_text(example)
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def ask(self, method, path, body=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
        c.request(method, path, body, headers)
        r = c.getresponse()
        out = r.status, r.getheader("X-Rev"), r.read()
        c.close()
        return out

    def test_save_and_stale_save(self):
        _, rev, raw = self.ask("GET", "/data")
        doc = json.loads(raw)
        doc["projects"][0]["name"] = "Renamed"
        self.assertEqual(self.ask("PUT", "/data", json.dumps(doc), **{"X-Rev": rev})[0], 200)
        self.assertEqual(json.loads(server.DATA.read_text())["projects"][0]["name"], "Renamed")
        self.assertEqual(self.ask("PUT", "/data", json.dumps(doc), **{"X-Rev": rev})[0], 409)

    def test_refuses_bad_data_and_other_sites(self):
        rev = self.ask("GET", "/data")[1]
        for bad in ("{", "[]", '{"projects": [{"id": 1}]}'):
            self.assertEqual(self.ask("PUT", "/data", bad, **{"X-Rev": rev})[0], 400)
        self.assertEqual(self.ask("GET", "/data", Host="evil.test")[0], 403)
        self.assertEqual(self.ask("GET", "/todo.json")[0], 404)

    def test_page_has_workspaces(self):
        page = self.ask("GET", "/")[2].decode()
        self.assertNotIn("/*WORKSPACES*/", page)
        self.assertIn(json.dumps(config.NAMES[0]), page)

    def test_config(self):
        self.assertEqual(config.parse({"workspaces": [{"name": "A"}]})[0]["colors"], config.COLORS[0])
        for bad in ([], [{"name": "Other"}], [{"name": "A"}, {"name": "A"}], [{"name": "A", "colors": ["red"]}], [{"name": c} for c in "ABCD"]):
            with self.assertRaises(ValueError):
                config.parse({"workspaces": bad})

    def test_usage_counts(self):
        from datetime import datetime, timedelta, timezone
        t0 = datetime.now(timezone.utc) - timedelta(hours=2)
        at = lambda s: (t0 + timedelta(seconds=s)).isoformat().replace("+00:00", "Z")
        human = lambda i, s: {"type": "user", "uuid": i, "timestamp": at(s), "origin": {"kind": "human"}, "message": {"content": "private text"}}
        reply = lambda i, s, n: {"type": "assistant", "uuid": i, "timestamp": at(s), "message": {"id": "m1", "usage": {"input_tokens": 10, "output_tokens": n, "cache_read_input_tokens": 999}}}
        for folder, lines in {"-me-A-x": [human("a", 0), reply("b", 30, 5), reply("c", 40, 20), human("d", 5000)], "-me-A-b": [human("e", 3000)], "-me-Z": [human("f", 0)]}.items():
            (usage.LOGS / folder).mkdir(parents=True)
            (usage.LOGS / folder / "s.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        for _ in range(2):   # reading again must not count anything twice
            raw = self.ask("GET", "/usage")[2].decode()
            first = json.loads(raw)["workspaces"][config.NAMES[0]]
            self.assertEqual((round(first["claude"]), first["tokens"], round(first["you"])), (40, 30, 660))
        self.assertNotIn("private text", raw)

    def test_agents_and_skills(self):
        from datetime import datetime, timezone
        at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        call = lambda i, name, **given: {"type": "tool_use", "id": i, "name": name, "input": {"prompt": "private text", **given}}
        line = lambda mid, n, *blocks: json.dumps({"type": "assistant", "uuid": mid, "timestamp": at, "message": {"id": mid, "usage": {"output_tokens": n}, "content": list(blocks)}}) + "\n"
        main = line("m1", 5, call("c1", "Agent", subagent_type="Explore"), call("c2", "Skill", skill="charts")) + line("m2", 5, call("c3", "Agent"), call("c4", "Bash"))
        (usage.LOGS / "-me-A" / "s" / "subagents").mkdir(parents=True)
        (usage.LOGS / "-me-A" / "s.jsonl").write_text(main)
        (usage.LOGS / "-me-A" / "copy.jsonl").write_text(main)   # a forked session repeats its parent's lines
        (usage.LOGS / "-me-A" / "s" / "subagents" / "a.jsonl").write_text(line("m3", 70))
        raw = self.ask("GET", "/usage")[2].decode()
        self.assertEqual(json.loads(raw)["helpers"], {"agents": {"Explore": 1, "general-purpose": 1}, "skills": {"charts": 1}, "agentTokens": 70})
        self.assertNotIn("private text", raw)


    def test_model_calls(self):
        from datetime import datetime, timedelta, timezone
        t0 = datetime.now(timezone.utc) - timedelta(hours=1)
        at = lambda s: (t0 + timedelta(seconds=s)).isoformat().replace("+00:00", "Z")
        call = lambda i, name, **given: {"type": "tool_use", "id": i, "name": name, "input": given}
        reply = lambda i, s, model, *blocks: {"type": "assistant", "uuid": i, "timestamp": at(s), "message": {"id": i, "model": model, "usage": {"output_tokens": 10}, "content": list(blocks)}}
        answer = lambda i, s, *ids: {"type": "user", "uuid": i, "timestamp": at(s), "message": {"content": [{"type": "tool_result", "tool_use_id": x, "content": "private text"} for x in ids]}}
        lines = [{"type": "user", "uuid": "u0", "timestamp": at(0), "origin": {"kind": "human"}, "message": {"content": "private text"}},
                 reply("r1", 20, "claude-opus-5-5", call("b1", "Bash", command="cd x && ~/.local/bin/mflux-generate-flux2 --model flux2-klein-4b --prompt 'private text'; acestep-generate --x"),
                       call("b2", "Bash", command="grep 'ollama run nope' notes; ollama run --help"), call("c1", "mcp__farmodel__ask", content="private text"),
                       call("o1", "mcp__ollama__ollama_chat", model="mistral:7b")),
                 answer("u1", 50, "b1", "b2", "c1", "o1"), reply("r2", 60, "claude-haiku-5-5")]
        self.addCleanup(setattr, config, "REMOTE", config.REMOTE); config.REMOTE = {"farmodel": "Far model"}
        (usage.LOGS / "-me-A").mkdir(parents=True)
        for name in ("s.jsonl", "copy.jsonl"):   # a copied session must not count twice
            (usage.LOGS / "-me-A" / name).write_text("".join(json.dumps(x) + "\n" for x in lines))
        raw = self.ask("GET", "/usage")[2].decode()
        got = {m["name"]: (m["family"], m["calls"], round(m["secs"]), m["tokens"]) for m in json.loads(raw)["models"]}
        self.assertEqual(got, {"Opus 5.5": ("claude", 1, 20, 10), "Haiku 5.5": ("claude", 1, 10, 10), "FLUX flux2-klein-4b": ("local", 1, 30, 0),
                               "ACE-Step": ("local", 1, 30, 0), "Ollama mistral:7b": ("local", 1, 30, 0), "Far model": ("remote", 1, 30, 0)})
        self.assertNotIn("private text", raw)


class Shared(Board):
    """The view-only door, opened on 127.0.0.1 with a temporary password."""

    def setUp(self):
        super().setUp()
        for name, value in [("PASSWORD", self.dir / "password.json")]:
            self.addCleanup(setattr, share, name, getattr(share, name))
            setattr(share, name, value)
        share._sessions.clear()
        share._wrong.clear()
        self.open("127.0.0.0/8")

    def open(self, network):
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), share.make_handler(server.Handler, server.page, {"address": "127.0.0.1", "network": network}))
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def sign_in(self, password):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.server_port)
        c.request("POST", "/login", "password=" + password, {"Content-Type": "application/x-www-form-urlencoded"})
        r = c.getresponse()
        c.close()
        return r.status, (r.getheader("Set-Cookie") or "").split(";")[0]

    # these belong to the editable board only
    test_save_and_stale_save = test_refuses_bad_data_and_other_sites = test_page_has_workspaces = test_config = test_usage_counts = test_agents_and_skills = test_model_calls = None

    def test_nothing_without_signing_in(self):
        self.assertEqual(self.sign_in("")[0], 401)   # no password set yet, so nothing works
        share.save_password("a long password")
        for path in ("/data", "/usage", "/todo.json", "/password.json"):
            self.assertEqual(self.ask("GET", path)[0], 401)
            self.assertEqual(self.ask("GET", path, Cookie="board=guess")[0], 401)
        self.assertEqual(self.ask("GET", "/")[0], 303)
        self.assertNotIn("a long password", share.PASSWORD.read_text())
        self.assertEqual(share.PASSWORD.stat().st_mode & 0o777, 0o600)

    def test_signed_in_is_view_only(self):
        share.save_password("a long password")
        status, cookie = self.sign_in("a+long+password")
        self.assertEqual(status, 303)
        self.assertIn(b"VIEW=true", self.ask("GET", "/", Cookie=cookie)[2])
        _, rev, raw = self.ask("GET", "/data", Cookie=cookie)
        self.assertEqual(self.ask("PUT", "/data", raw, Cookie=cookie, **{"X-Rev": rev})[0], 403)
        self.assertEqual(self.ask("GET", "/password.json", Cookie=cookie)[0], 404)
        self.assertEqual(self.ask("GET", "/data", Cookie=cookie, Host="evil.test")[0], 403)
        self.ask("POST", "/logout", Cookie=cookie)
        self.assertEqual(self.ask("GET", "/data", Cookie=cookie)[0], 401)

    def test_new_password_signs_out(self):
        share.save_password("a long password")
        cookie = self.sign_in("a+long+password")[1]
        share.save_password("another password")
        self.assertEqual(self.ask("GET", "/data", Cookie=cookie)[0], 401)

    def test_guessing_is_slowed(self):
        share.save_password("a long password")
        self.assertEqual([self.sign_in("nope")[0] for _ in range(6)], [401] * 5 + [429])
        self.assertEqual(self.sign_in("a+long+password")[0], 429)

    def test_other_networks_refused(self):
        share.save_password("a long password")
        self.open("10.0.0.0/8")
        self.assertEqual(self.ask("GET", "/login")[0], 403)
        self.assertEqual(self.sign_in("a+long+password")[0], 403)

    def test_share_settings(self):
        self.assertIsNone(config.parse_share({}))
        config.parse_share({"share": {"address": "192.168.1.20", "network": "192.168.1.0/24"}})
        for a, n in [("0.0.0.0", "0.0.0.0/0"), ("192.168.1.20", "192.168.2.0/24"), ("8.8.8.8", "8.8.8.0/24")]:
            with self.assertRaises(ValueError):
                config.parse_share({"share": {"address": a, "network": n}})


if __name__ == "__main__":
    unittest.main()
