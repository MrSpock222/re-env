"""The suite side of the Kontrollzentrale: control_bridge.py, the re_start.py options it
uses (--with, --no-preflight, the @kz line) and the workspace focus/embed files.
Runs on Windows, macOS and Linux without Docker or ARTEX:  python -m unittest discover tests/python"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
TMP = tempfile.mkdtemp(prefix="kz-root-")
os.environ["RE_ENV_HOME"] = TMP
os.environ["ARTEX_URL"] = "http://127.0.0.1:9"   # nothing listens there
sys.path.insert(0, str(REPO))

import re_start as rs  # noqa: E402
import workspace as ws  # noqa: E402


class FakeClient:
    def __init__(self):
        self.calls = []

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path == "/api/tasks" and method == "POST":
            return 200, json.dumps({"id": 42})
        return 200, "{}"


class ReStartTest(unittest.TestCase):
    def test_create_task_copies_extra_files_and_names_them(self):
        d = Path(tempfile.mkdtemp())
        main, dll = d / "app.exe", d / "helper.dll"
        main.write_bytes(b"MZ" + b"\0" * 2000)
        dll.write_bytes(b"MZ" + b"\1" * 2000)
        c = FakeClient()
        tid = rs.create_task(c, main, "goal", "name", extras=[dll, main])
        self.assertEqual(tid, "42")
        body = c.calls[0][2]
        self.assertIn("helper.dll", body["description"])
        self.assertTrue((rs.TASKS_DIR / "42" / "helper.dll").is_file())
        self.assertTrue((rs.TASKS_DIR / "42" / "app.exe").is_file())

    def test_api_mode(self):
        """Engine "api": no launcher, "Anthropic API" profiles with the stored key, no host tools
        promised to ARTEX's own agents."""
        rs.ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.assertEqual(rs.engine(), "claude")
        self.assertEqual(rs.profile_name("opus", "high"), "Claude Code - Opus 5.6 - high")
        rs.ENGINE_FILE.write_text("api\n", encoding="utf-8")
        try:
            self.assertTrue(rs.api_mode())
            self.assertTrue(rs.ensure_launcher().startswith("not needed"))
            self.assertEqual(rs.profile_name("opus", "high"), "Anthropic API - Opus 5.6 - high")
            with self.assertRaises(RuntimeError):   # no key stored yet
                rs.ensure_profile(FakeClient(), "opus", "high", profiles=[])
            rs.store_api_key("sk-ant-test")
            if not rs.WIN:
                self.assertEqual(rs.API_KEY_FILE.stat().st_mode & 0o777, 0o600)
            c = FakeClient()
            c.request = lambda m, path, body=None: (c.calls.append((m, path, body)), (200, '{"id": 7}'))[1]
            self.assertEqual(rs.ensure_profile(c, "sonnet", "medium", profiles=[]), "7")
            body = c.calls[-1][2]
            self.assertEqual(body["api_key"], "sk-ant-test")
            self.assertEqual(body["model"], "claude-sonnet-5-5")
            d = Path(tempfile.mkdtemp())
            f = d / "a.bin"
            f.write_bytes(b"\0" * 100)
            c2 = FakeClient()
            rs.create_task(c2, f, "goal", "name")
            self.assertNotIn("re-tools", c2.calls[0][2]["description"].split("static")[0])
        finally:
            rs.ENGINE_FILE.unlink()
            rs.API_KEY_FILE.unlink(missing_ok=True)

    def test_backup_model_is_shown_per_agent(self):
        ds, qw = "aimlapi/deepseek-v4.1-flash-1214-uncensored", "aimlapi/qwen4-35b-a3b-uncensored"
        pool = {"enabled": True, "chain": [
            {"name": "DS", "model": ds, "active": True, "excluded": False, "state": "ok", "cooldown_secs": 0},
            {"name": "QW", "model": qw, "active": False, "excluded": False, "state": "ok"},
            {"name": "Opus", "model": "claude-opus-5-6", "active": False, "excluded": True}]}
        now = 1_000_000
        row = lambda a, m, ago: {"agent": a, "model": m, "profile": "", "status": "ok", "t": now - ago}
        calm = rs.llm_state(pool, [row("worker", ds, 5), row("main", ds, 30), row("btw", ds, 50)], now)
        self.assertFalse(calm["backup_active"])
        self.assertEqual([a["label"] for a in calm["agents"]], ["Main", "Worker", "Side Quests"])
        self.assertEqual([b["model"] for b in calm["backups"]], [qw])    # excluded profiles are no backup
        self.assertEqual(rs.llm_events(None, calm), [])
        # the worker and the side questions went to Qwen; Main is still on DeepSeek
        hot = rs.llm_state(pool, [row("worker", qw, 2), row("main", ds, 3), row("btw", qw, 4)], now)
        self.assertTrue(hot["backup_active"])
        self.assertEqual(hot["backup_agents"], ["Worker", "Side Quests"])
        ev = rs.llm_events(calm, hot)
        self.assertEqual([(e["kind"], e["agent"]) for e in ev], [("backup", "Worker"), ("backup", "Side Quests")])
        self.assertIn("Qwen4 35B A3B Uncensored statt DeepSeek V4.1 Flash 1214 Uncensored", ev[0]["text"])
        self.assertEqual(rs.llm_events(hot, hot), [])                    # no new call, no new message
        # a backup call from long ago keeps its mark but no longer counts as "Backup aktiv"
        old = rs.llm_state(pool, [row("worker", ds, 1), row("btw", qw, 3600)], now)
        self.assertFalse(old["backup_active"])
        self.assertTrue(old["agents"][1]["backup"])
        back = rs.llm_events(hot, old)
        self.assertEqual([(e["kind"], e["agent"]) for e in back], [("back", "Worker")])
        # the selected model blocked by the breaker
        pool["chain"][0].update(state="tripped", cooldown_secs=700)
        blocked = rs.llm_state(pool, [row("worker", ds, 900)], now)
        self.assertTrue(blocked["backup_active"])
        self.assertEqual([e["kind"] for e in rs.llm_events(calm, blocked)], ["blocked"])
        self.assertEqual(rs.failover_reason_text('Post "https://api.aimlapi.com/v1/chat/completions": failed to resolve endpoint host'),
                         "AI/ML API nicht erreichbar (DNS, Internet weg?)")
        self.assertEqual(rs.failover_reason_text("status 503 from upstream"), "Serverfehler (503)")
        self.assertIsNone(rs.llm_usage_last("3; drop table x"))          # only task numbers reach SQL

    def test_failover_stays_with_one_provider(self):
        """AI/ML API mode: the chain is the active profile, then Qwen4; no Claude profile in it.
        Back on Claude Code a Claude profile is the active one again."""
        class Artex(FakeClient):
            def __init__(self, profiles):
                super().__init__()
                self.profiles, self.settings = profiles, {}

            def request(self, method, path, body=None):
                self.calls.append((method, path, body))
                if path == "/api/llm/profiles" and method == "GET":
                    return 200, json.dumps({"profiles": self.profiles})
                if path == "/api/llm/profiles" and method == "POST":
                    for p in self.profiles:
                        if p["id"] == body.get("id"):
                            p.update(body)
                            return 200, json.dumps({"id": p["id"]})
                    self.profiles.append(dict(body, id=len(self.profiles) + 1))
                    return 200, json.dumps({"id": len(self.profiles)})
                if path == "/api/llm/profiles/active":
                    for p in self.profiles:
                        p["is_default"] = p["id"] == body["id"]
                if path == "/api/settings":
                    self.settings.update(body)
                return 200, "{}"

        rs.ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
        rs.ENGINE_FILE.write_text("api\n", encoding="utf-8")
        try:
            names = ["Claude Code - Opus 5.6 - high", "Anthropic API - Opus 5.6 - high",
                     rs.profile_name("deepseek-uncensored", "high"), rs.profile_name("deepseek-uncensored", "max"),
                     rs.profile_name("qwen4-uncensored", "high")]
            models = ["claude-opus-5-6", "claude-opus-5-6", rs.MODELS["deepseek-uncensored"][0],
                      rs.MODELS["deepseek-uncensored"][0], rs.MODELS["qwen4-uncensored"][0]]
            profiles = [{"id": i + 1, "name": n, "model": m, "priority": 0, "pool_exclude": False,
                         "is_default": i == 2, "api_key_hint": "x"} for i, (n, m) in enumerate(zip(names, models))]
            c = Artex(profiles)
            allowed = ["deepseek-uncensored", "qwen4-uncensored"]
            msg = rs.set_failover(c, "aimlapi", profiles, profiles[2], allowed)
            self.assertIn("Qwen4 35B A3B Uncensored - high", msg)
            self.assertEqual([p["name"] for p in c.profiles if not p["pool_exclude"]], [names[2], names[4]])
            self.assertEqual(c.profiles[4]["priority"], rs.BACKUP_PRIORITY)
            self.assertEqual(c.settings, {"llm_pool_enabled": True, "llm_pool_bind_fallback": True})
            self.assertTrue(all("api_key_hint" not in b and "is_default" not in b
                                for m, path, b in c.calls if m == "POST" and path == "/api/llm/profiles"))
            # Qwen itself selected: no second Qwen as its backup; a key without a backup model: off
            msg = rs.set_failover(c, "aimlapi", c.profiles, c.profiles[4], allowed)
            self.assertTrue(msg.startswith("off"))
            self.assertEqual([p["name"] for p in c.profiles if not p["pool_exclude"]], [names[4]])
            self.assertFalse(c.settings["llm_pool_enabled"])
            self.assertTrue(rs.profile_body("opus", "high")["pool_exclude"])    # new profiles stay out
            # back on Claude Code: a DeepSeek profile must not stay the active one
            rs.ENGINE_FILE.write_text("claude\n", encoding="utf-8")
            for p in c.profiles:
                p["is_default"] = p["id"] == 3
            self.assertIn("Claude Code - Opus 5.6 - high", rs.claude_setup(c))
            self.assertEqual([p["name"] for p in c.profiles if p["is_default"]], [names[0]])
            self.assertTrue(rs.claude_setup(c).startswith("active profile Claude Code"))
        finally:
            rs.ENGINE_FILE.unlink()

    def test_clean_api_key(self):
        """Pasted keys lose bracketed-paste markers, line breaks, spaces and quotes."""
        self.assertEqual(rs.clean_api_key("\x1b[200~sk-abc_123\x1b[201~\n"), "sk-abc_123")
        self.assertEqual(rs.clean_api_key("[200~abc[201~"), "abc")
        self.assertEqual(rs.clean_api_key(' "Bearer abc" '), "abc")
        self.assertEqual(rs.clean_api_key("ab\tc\r"), "abc")

    def test_aimlapi_deepseek(self):
        """DeepSeek V4.1 Flash through AI/ML API: API mode only, OpenAI-compatible profiles with
        the AI/ML API key, offered only once that key is stored, no xhigh effort."""
        aiml = rs.PROVIDERS["aimlapi"]["key_file"]
        rs.ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.assertNotIn("deepseek", rs.available_models())       # Claude Code engine
        with self.assertRaises(RuntimeError):
            rs.ensure_profile(FakeClient(), "deepseek", "high", profiles=[])
        rs.ENGINE_FILE.write_text("api\n", encoding="utf-8")
        try:
            self.assertEqual(rs.profile_name("deepseek", "xhigh"), "AI/ML API - DeepSeek V4.1 Flash 1214 - max")
            with self.assertRaises(RuntimeError):   # no AI/ML API key yet
                rs.ensure_profile(FakeClient(), "deepseek", "high", profiles=[])
            rs.store_api_key("aiml-test", "aimlapi")
            if not rs.WIN:
                self.assertEqual(aiml.stat().st_mode & 0o777, 0o600)
            aiml_models = [m for m in rs.MODELS if rs.provider_of(m) == "aimlapi"]
            self.assertEqual(list(rs.available_models()), aiml_models)   # only that key stored
            self.assertEqual(rs.default_model(), "deepseek")
            rs.store_allowed(["deepseek-uncensored", "qwen4-max"])       # what the key may use
            self.assertEqual(list(rs.available_models()), ["deepseek-uncensored", "qwen4-max"])
            self.assertEqual(rs.default_model(), "deepseek-uncensored")
            self.assertEqual(rs.profile_name("qwen4-max", "max"), "AI/ML API - Qwen4 Max - xhigh")
            self.assertEqual(rs.profile_body("qwen4-max", "medium")["reasoning_effort"], "high")
            self.assertEqual(rs.profile_body("deepseek-uncensored", "high")["model"],
                             "aimlapi/deepseek-v4.1-flash-1214-uncensored")
            rs.AIMLAPI_MODELS_FILE.unlink()
            # the probe: refusals (403) drop a model, a slow answer keeps it, a 401 stops it
            answers = {"deepseek/deepseek-v4.1-flash-1214": "invalid: HTTP 403: not allowed",
                       "aimlapi/deepseek-v4.1-flash-1214-uncensored": "ok",
                       "aimlapi/qwen4-35b-a3b-uncensored": "timeout (no answer within 20 s)"}
            real = rs.check_api_key
            rs.check_api_key = lambda key, prov="", model="", timeout=30: answers.get(model, "invalid: HTTP 403: no")
            try:
                self.assertEqual(rs.probe_aimlapi("k"), (["deepseek-uncensored", "qwen4-uncensored"], ""))
                rs.check_api_key = lambda *a, **k: "invalid: HTTP 401: bad key"
                self.assertEqual(rs.probe_aimlapi("k"), ([], "invalid: HTTP 401: bad key"))
                rs.check_api_key = lambda *a, **k: "not reachable (x)"
                self.assertEqual(rs.probe_aimlapi("k"), ([], "not reachable (x)"))
            finally:
                rs.check_api_key = real
            c = FakeClient()
            c.request = lambda m, path, body=None: (c.calls.append((m, path, body)), (200, '{"id": 9}'))[1]
            self.assertEqual(rs.ensure_profile(c, "deepseek", "high", profiles=[]), "9")
            body = c.calls[-1][2]
            self.assertEqual(body["format"], "openai")
            self.assertEqual(body["base_url"], "https://api.aimlapi.com/v1")
            self.assertEqual(body["model"], "deepseek/deepseek-v4.1-flash-1214")
            self.assertEqual(body["api_key"], "aiml-test")
            self.assertEqual(body["context_window_k"], 1024)
            # an existing profile is reused, and Anthropic models stay out without their key
            got = rs.ensure_profile(FakeClient(), "deepseek", "high",
                                    profiles=[{"id": 3, "name": "AI/ML API - DeepSeek V4.1 Flash 1214 - high"}])
            self.assertEqual(got, "3")
            rs.store_api_key("sk-ant-test")
            self.assertIn("opus", rs.available_models())
            self.assertEqual(rs.default_model(), "opus")
            self.assertEqual(rs.profile_name("opus", "high"), "Anthropic API - Opus 5.6 - high")
        finally:
            rs.ENGINE_FILE.unlink()
            rs.API_KEY_FILE.unlink(missing_ok=True)
            aiml.unlink(missing_ok=True)
            rs.AIMLAPI_MODELS_FILE.unlink(missing_ok=True)

    def test_log_window_is_skipped_inside_the_app(self):
        os.environ["RE_ENV_KZ"] = "1"
        try:
            self.assertEqual(rs.ensure_log_window(), "in der Kontrollzentrale")
        finally:
            os.environ.pop("RE_ENV_KZ")

    def test_options_exist(self):
        out = subprocess.run([sys.executable, str(REPO / "re_start.py"), "--help"], capture_output=True, text=True,
                             env=dict(os.environ, PYTHONIOENCODING="utf-8")).stdout
        self.assertIn("--with", out)
        self.assertIn("--no-preflight", out)

    def test_kz_mark(self):
        import io
        from contextlib import redirect_stdout
        os.environ["RE_ENV_KZ"] = "1"
        try:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rs.kz_mark("7")
            self.assertEqual(buf.getvalue().strip(), "@kz task=7")
        finally:
            os.environ.pop("RE_ENV_KZ")


class WorkspaceTest(unittest.TestCase):
    def test_embedded_follows_the_mark_and_force_front(self):
        ws.KZ_MARK.unlink(missing_ok=True)
        self.assertFalse(ws.embedded())
        ws.KZ_MARK.parent.mkdir(parents=True, exist_ok=True)
        ws.KZ_MARK.write_text("{}")
        self.assertTrue(ws.embedded())
        os.environ["RE_ENV_FORCE_FRONT"] = "1"
        try:
            self.assertFalse(ws.embedded())
        finally:
            os.environ.pop("RE_ENV_FORCE_FRONT")
        old = time.time() - 300
        os.utime(ws.KZ_MARK, (old, old))
        self.assertFalse(ws.embedded())

    def test_focus_event(self):
        ws.focus_event("imhex", "/x/spool.exe", select=[1, 2])
        last = json.loads(ws.FOCUS_LOG.read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual((last["tool"], last["file"], last["select"]), ("imhex", "spool.exe", [1, 2]))


class BridgeTest(unittest.TestCase):
    def test_json_lines_protocol(self):
        p = subprocess.Popen([sys.executable, "-u", str(REPO / "control_bridge.py")], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, text=True, encoding="utf-8", env=dict(os.environ))
        try:
            self.assertEqual(json.loads(p.stdout.readline())["event"], "ready")
            f = Path(TMP) / "sample.bin"
            f.write_bytes(b"\0" * 64)
            for i, (cmd, args) in enumerate([("hello", {}), ("inspect", {"path": str(f)}), ("nope", {})], 1):
                p.stdin.write(json.dumps({"id": i, "cmd": cmd, "args": args}) + "\n")
            p.stdin.flush()
            answers = {}
            while len(answers) < 3:
                m = json.loads(p.stdout.readline())
                answers[m["id"]] = m
            self.assertTrue(answers[1]["ok"])
            self.assertIn("opus", [m["key"] for m in answers[1]["result"]["models"]])
            self.assertEqual(answers[2]["result"]["kind"], "file")
            self.assertEqual(len(answers[2]["result"]["sha256"]), 64)
            self.assertFalse(answers[3]["ok"])
        finally:
            p.stdin.close()
            p.wait(10)

    def test_status_in_api_mode(self):
        rs.ENGINE_FILE.parent.mkdir(parents=True, exist_ok=True)
        rs.ENGINE_FILE.write_text("api\n", encoding="utf-8")
        try:
            r = subprocess.run([sys.executable, str(REPO / "control_bridge.py"), "status"], capture_output=True,
                               text=True, encoding="utf-8", env=dict(os.environ), timeout=120)
            launcher = next(p for p in json.loads(r.stdout)["parts"] if p["key"] == "launcher")
            self.assertTrue(launcher["ok"])
            self.assertEqual(launcher["name"], "ARTEX per API")
        finally:
            rs.ENGINE_FILE.unlink()

    def test_status_without_suite(self):
        r = subprocess.run([sys.executable, str(REPO / "control_bridge.py"), "status"], capture_output=True, text=True,
                           encoding="utf-8", env=dict(os.environ), timeout=120)
        st = json.loads(r.stdout)
        keys = [p["key"] for p in st["parts"]]
        self.assertEqual(keys[:5], ["docker", "artex", "launcher", "retools", "ghidra"])
        self.assertFalse(next(p for p in st["parts"] if p["key"] == "artex")["ok"])


if __name__ == "__main__":
    unittest.main()


class GhidraLiveSourceTest(unittest.TestCase):
    """The suite check starts Ghidra Live in the tool container when it is set up, so the
    host's Ghidra Live does not take its port."""

    def _ensure(self, gui, up_after_start=True, launcher=False):
        from unittest import mock
        opened = []
        state = {"up": False}

        def start(log):
            state["up"] = up_after_start
        if gui is not None:
            gui.start = start
        with tempfile.TemporaryDirectory() as d, \
             mock.patch.object(rs, "DESKTOP", Path(d)), \
             mock.patch.object(rs, "_gui_container", return_value=gui), \
             mock.patch.object(rs, "http_up", side_effect=lambda *_a, **_k: state["up"]), \
             mock.patch.object(rs, "wait", side_effect=lambda check, *_a: check()), \
             mock.patch.object(rs, "open_file", side_effect=opened.append):
            if launcher:
                name = "Ghidra Live (Claude).cmd" if rs.WIN else "Ghidra Live (Claude).command"
                (Path(d) / name).write_text("")
            return rs.ensure_ghidra(), opened

    def test_container_when_its_image_exists(self):
        res, opened = self._ensure(type("G", (), {})(), launcher=True)
        self.assertEqual(res, "started (tool container)")
        self.assertEqual(opened, [])

    def test_host_launcher_without_the_container(self):
        res, opened = self._ensure(None, launcher=True)
        self.assertEqual(len(opened), 1)

    def test_host_launcher_when_the_container_fails(self):
        res, opened = self._ensure(type("G", (), {})(), up_after_start=False, launcher=True)
        self.assertEqual(len(opened), 1)
        self.assertIn("tool container", res)
