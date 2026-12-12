"""Run with: python3 -m unittest discover tests    (uses temporary files, never your list)"""
import http.client, json, sys, tempfile, threading, unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import config, server, usage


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
        for store in (usage._files, usage._seen, usage._time, usage._tokens):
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


if __name__ == "__main__":
    unittest.main()
