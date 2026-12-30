"""The tool container (re_gui.py, gui-container/): paths and mounts per platform, the docker
run line, the pin, workspace.py handing tools to the container, the window list parser and
the pyghidra-mcp Windows-path patch. No Docker needed:  python -m unittest discover tests/python"""
import contextlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[3]
os.environ.setdefault("RE_ENV_HOME", tempfile.mkdtemp(prefix="kz-gui-"))
# the x86_64 image unless a test says otherwise (the Mac CI runner and Apple Silicon are ARM)
os.environ["RE_GUI_ARCH"] = "amd64"
sys.path.insert(0, str(REPO))

import re_gui  # noqa: E402
import workspace as ws  # noqa: E402


def load_ctl():
    spec = importlib.util.spec_from_file_location("gui_ctl", REPO / "gui-container" / "ctl.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class PathsTest(unittest.TestCase):
    def test_posix_home_is_mounted_at_the_same_path(self):
        self.assertEqual(re_gui.to_container("/Users/rudi/Downloads/a.exe", win=False, home="/Users/rudi"),
                         "/Users/rudi/Downloads/a.exe")
        self.assertIsNone(re_gui.to_container("/Volumes/USB/a.exe", win=False, home="/Users/rudi"))
        self.assertIsNone(re_gui.to_container("/Users/rudiX/a.exe", win=False, home="/Users/rudi"))

    def test_windows_drives(self):
        self.assertEqual(re_gui.to_container(r"J:\GitHub\spool\a b.exe", win=True), "/host/j/GitHub/spool/a b.exe")
        self.assertEqual(re_gui.to_container("C:/Users/rudi/x.dll", win=True), "/host/c/Users/rudi/x.dll")
        self.assertIsNone(re_gui.to_container(r"\\server\share\x", win=True))

    def test_run_line_posix(self):
        a = re_gui.run_args(win=False, home="/Users/rudi", uid="501:20")
        s = " ".join(a)
        self.assertIn("-p 127.0.0.1:6080:6080", s)        # only this computer reaches the screen
        self.assertIn("-p 127.0.0.1:8765:8765", s)        # Ghidra Live MCP where Claude expects it
        self.assertIn("-v /Users/rudi:/Users/rudi:ro", s)  # files read-only
        self.assertIn("--cap-drop ALL", s)
        self.assertIn("--user 501:20", s)
        self.assertIn("--platform linux/amd64", s)
        self.assertEqual(a[-1], re_gui.IMAGE)

    def test_run_line_windows(self):
        s = " ".join(re_gui.run_args(win=True, drives=["C", "J"]))
        self.assertIn("-v C:\\:/host/c:ro", s)
        self.assertIn("-v J:\\:/host/j:ro", s)
        self.assertIn("RE_GUI_PATHMAP=windows", s)
        self.assertNotIn("--user", s)

    def test_files_outside_the_mounts_are_copied_in(self):
        src = Path(tempfile.mkdtemp()) / "x.bin"
        src.write_bytes(b"abc")
        with mock.patch.object(re_gui, "to_container", side_effect=lambda p, *a, **k: p if "gui-share" in p else None), \
             mock.patch.object(re_gui, "SHARE", Path(tempfile.mkdtemp()) / "gui-share"):
            inside = re_gui._container_file(str(src))
            self.assertIn("gui-share", inside)
            self.assertEqual(Path(inside).read_bytes(), b"abc")


class BuildTest(unittest.TestCase):
    def test_context_files_exist_and_hash_is_stable(self):
        for n in re_gui.CONTEXT_FILES:
            self.assertTrue((REPO / "gui-container" / n).is_file(), n)
        self.assertEqual(re_gui.context_hash(), re_gui.context_hash())
        self.assertRegex(re_gui._requirements(), r"pyghidra-mcp==")

    def test_dockerfile_uses_the_installers_ghidra(self):
        df = (REPO / "gui-container" / "Dockerfile").read_text(encoding="utf-8")
        sh = (REPO / "install-macos.sh").read_text(encoding="utf-8")
        for key in ("GHIDRA_TAG", "GHIDRA_SHA"):
            want = next(ln.split("=", 1)[1].strip('"') for ln in sh.splitlines() if ln.startswith(key + "="))
            self.assertIn(f"ARG {key}={want}", df, key)


class PinTest(unittest.TestCase):
    def test_pin_keeps_the_persons_choice(self):
        with mock.patch.object(re_gui, "PIN", Path(tempfile.mkdtemp()) / "gui-pin"), \
             mock.patch.object(re_gui, "_ctl", side_effect=lambda *a, **k: " ".join(a)) as ctl, \
             mock.patch.object(re_gui, "_container_file", side_effect=lambda p: p):
            re_gui.pin("imhex")
            self.assertIn("--no-raise", re_gui.show("ghidra", auto=True))
            self.assertNotIn("--no-raise", re_gui.show("imhex", "/f", select=[1, 9], auto=True))
            self.assertNotIn("--no-raise", re_gui.show("ghidra", auto=False))   # asked by hand
            re_gui.pin("off")
            self.assertNotIn("--no-raise", re_gui.show("ghidra", auto=True))
            self.assertEqual(ctl.call_args_list[1].args, ("open", "imhex", "/f", "1", "9"))


class WorkspaceRoutingTest(unittest.TestCase):
    def test_gui_tools_go_to_the_container_while_it_runs(self):
        with mock.patch.object(ws, "_gui_running", return_value=True), \
             mock.patch.object(re_gui, "show", return_value="in container") as show, \
             mock.patch.object(ws, "_platform_show", return_value="desktop") as plat:
            self.assertEqual(ws.show("imhex", "/f", auto=True, select=[0, 15]), "in container")
            show.assert_called_once_with("imhex", "/f", select=[0, 15], auto=True)
            self.assertEqual(ws.show("x64dbg", "/f"), "desktop")   # Windows-only tools stay
            plat.assert_called_once()

    def test_desktop_when_the_container_is_off(self):
        with mock.patch.object(ws, "_gui_running", return_value=False), \
             mock.patch.object(ws, "_platform_show", return_value="desktop"):
            self.assertEqual(ws.show("ghidra"), "desktop")

    def test_running_needs_mark_and_port(self):
        root = Path(tempfile.mkdtemp())
        srv = socket.socket()
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        try:
            with mock.patch.object(re_gui, "MARK", root / "gui-container.json"), mock.patch.object(re_gui, "VNC_PORT", port):
                self.assertFalse(re_gui.running())
                (root / "gui-container.json").write_text("{}")
                self.assertTrue(re_gui.running())
        finally:
            srv.close()


class HostCheckTest(unittest.TestCase):
    """re_gui.py host-check: the desktop launcher "Ghidra Live (Claude)" must not start a
    second Ghidra Live on port 8765 next to the tool container (it died with SystemExit: 3)."""

    def check(self, port_busy: bool, mark: bool, st="running", ask=False):
        root = Path(tempfile.mkdtemp())
        if mark:
            (root / "gui-container.json").write_text("{}")
        out = []
        state = mock.patch.object(re_gui, "state", side_effect=st) if isinstance(st, BaseException) \
            else mock.patch.object(re_gui, "state", return_value=st)
        with mock.patch.object(re_gui, "MARK", root / "gui-container.json"), state, \
             mock.patch.object(re_gui, "_port_open", side_effect=lambda p: port_busy and p == re_gui.HOST_PORT), \
             mock.patch("builtins.print", side_effect=lambda *a, **k: out.append(" ".join(map(str, a)))):
            rc = re_gui.host_check(ask=ask)
        return rc, "\n".join(out)

    def test_free_port_starts(self):
        rc, out = self.check(port_busy=False, mark=False)
        self.assertEqual((rc, out), (0, ""))

    def test_container_running_blocks_with_hint(self):
        rc, out = self.check(port_busy=True, mark=True)
        self.assertEqual(rc, re_gui.BUSY)
        self.assertIn("Tool-Container", out)
        self.assertIn(re_gui.URL, out)
        self.assertIn("Kontrollzentrale", out)
        self.assertIn("stop", out)

    def test_container_starting_blocks_too(self):
        # start mark written, port not answering yet: the container still holds the Live project
        rc, out = self.check(port_busy=False, mark=True)
        self.assertEqual(rc, re_gui.BUSY)
        self.assertIn("Tool-Container", out)

    def test_other_host_window_blocks(self):
        rc, out = self.check(port_busy=True, mark=False, st="missing")
        self.assertEqual(rc, re_gui.BUSY)
        self.assertIn("Port 8765", out)
        self.assertNotIn("Tool-Container", out)

    def test_stale_mark_without_container_starts(self):
        self.assertEqual(self.check(port_busy=False, mark=True, st="exited")[0], 0)

    def test_no_docker_does_not_crash(self):
        self.assertEqual(self.check(port_busy=False, mark=True, st=FileNotFoundError("docker"))[0], 0)
        self.assertEqual(self.check(port_busy=True, mark=False,
                                    st=subprocess.TimeoutExpired("docker", 15))[0], re_gui.BUSY)

    def test_ask_opens_the_view_only_on_yes(self):
        import webbrowser
        for answer, opened in (("j", True), ("", False)):
            with mock.patch("sys.stdin") as stdin, mock.patch("builtins.input", return_value=answer), \
                 mock.patch.object(webbrowser, "open") as wb:
                stdin.isatty.return_value = True
                self.assertEqual(self.check(port_busy=True, mark=True, ask=True)[0], re_gui.BUSY)
                self.assertEqual(wb.called, opened)
                if opened:
                    wb.assert_called_once_with(re_gui.URL)


class DesktopLauncherTest(unittest.TestCase):
    """The installers' "Ghidra Live (Claude)" launcher, rendered as the installer writes it and
    run with a stand-in re_gui.py (exit 3 = Ghidra Live runs already) and pyghidra-mcp."""

    def fake_root(self) -> Path:
        d = Path(tempfile.mkdtemp(prefix="kz-launcher-"))
        (d / "root").mkdir()
        (d / "root" / "re_gui.py").write_text(
            "import os, sys\n"
            "open(os.path.join(os.path.dirname(__file__), 'checked'), 'w').write(' '.join(sys.argv[1:]))\n"
            "sys.exit(int(os.environ.get('FAKE_RC', '0')))\n", encoding="utf-8")
        return d

    @unittest.skipIf(sys.platform == "win32", "bash launcher (macOS)")
    def test_macos_launcher(self):
        sh = (REPO / "install-macos.sh").read_text(encoding="utf-8")
        start = sh.index('cat > "$HOME/Desktop/Ghidra Live (Claude).command" <<EOF')
        block = sh[start:sh.index("\nEOF\n", start) + 5]
        self.assertIn("host-check --ask", block)
        for rc, started in (("3", False), ("0", True)):
            d = self.fake_root()
            (d / "Desktop").mkdir()
            venv = d / "venv" / "bin"
            venv.mkdir(parents=True)
            (venv / "python").symlink_to(sys.executable)
            (venv / "pyghidra-mcp").write_text(f'#!/bin/bash\necho "$@" > "{d}/started"\n')
            (venv / "pyghidra-mcp").chmod(0o755)
            env = dict(os.environ, HOME=str(d), FAKE_RC=rc)
            subprocess.run(["bash", "-c", f'G=/g JDK=/jdk VENV="{d}/venv" ROOT="{d}/root"\n{block}'],
                           env=env, check=True, timeout=30)
            launcher = d / "Desktop" / "Ghidra Live (Claude).command"
            r = subprocess.run(["bash", str(launcher)], env=env, stdin=subprocess.DEVNULL,
                               capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual((d / "root" / "checked").read_text(), "host-check --ask")
            self.assertEqual((d / "started").exists(), started, (rc, r.stdout, r.stderr))
            if started:
                self.assertIn("-p 8765", (d / "started").read_text())

    @unittest.skipUnless(sys.platform == "win32", "cmd launcher (Windows)")
    def test_windows_launcher(self):
        ps = (REPO / "install-windows.ps1").read_text(encoding="utf-8")
        start = ps.index('Write-Utf8 "$Desktop\\Ghidra Live (Claude).cmd" @"')
        body = ps[ps.index("\n", start) + 1:ps.index('\n"@', start)]
        self.assertIn("host-check --ask", body)
        for rc, started in (("3", False), ("0", True)):
            d = self.fake_root()
            text = body
            for var, val in (("$Ghidra", r"C:\g"), ("$Jdk", r"C:\jdk"), ("$Py", sys.executable),
                             ("$Root", str(d / "root")), ("$LiveProject", str(d / "live"))):
                text = text.replace(var, val)
            # pyghidra-mcp itself is not here: the line that starts it leaves a mark instead
            lines = [f'echo %* > "{d}\\started"' if "pyghidra-mcp.exe" in ln else ln
                     for ln in text.splitlines()]
            self.assertTrue(any("started" in ln for ln in lines))
            launcher = d / "launcher.cmd"
            launcher.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
            r = subprocess.run(["cmd", "/d", "/c", str(launcher)], env=dict(os.environ, FAKE_RC=rc),
                               input="\r\n\r\n", capture_output=True, text=True, timeout=60)
            self.assertEqual((d / "root" / "checked").read_text(), "host-check --ask", r.stdout + r.stderr)
            self.assertEqual((d / "started").exists(), started, (rc, r.stdout, r.stderr))


class CtlTest(unittest.TestCase):
    def test_window_list(self):
        ctl = load_ctl()
        out = "\n".join([
            "0x01400003  0 ghidra-Ghidra.ghidra-Ghidra  c1 Ghidra: Live",
            "0x01400010  0 ghidra-Ghidra.ghidra-Ghidra  c1 CodeBrowser: Live:/spool.exe",
            "0x01800002  0 imhex.imhex  c1 ImHex - spool.exe",
            "0x01a00002  0 die.Die  c1 Detect It Easy 3.10",
            "0x01c00002  0 xterm.XTerm  c1 bash",
        ])
        ws_ = ctl.parse_wmctrl(out, 0x01800002)
        self.assertEqual([w["tool"] for w in ws_], ["ghidra", "ghidra", "imhex", "die"])
        self.assertEqual([w["active"] for w in ws_], [False, False, True, False])
        self.assertEqual(max(ws_[:2], key=ctl.rank)["name"], "CodeBrowser: Live:/spool.exe")
        self.assertEqual(ws_[2]["id"], f"gui:{0x01800002}")


class PathPatchTest(unittest.TestCase):
    def test_patch_translates_windows_paths(self):
        d = Path(tempfile.mkdtemp()) / "pyghidra_mcp"
        d.mkdir()
        (d / "__init__.py").write_text("")
        (d / "mcp_tools.py").write_text(
            "def _get_pyghidra_context(ctx):\n    return ctx\n\n"
            "def import_binary(binary_path: str, ctx):\n"
            '    """Import."""\n'
            "    pyghidra_context = _get_pyghidra_context(ctx)\n"
            "    return pyghidra_context.import_binary_backgrounded(binary_path)\n")
        env = {**os.environ, "PYTHONPATH": str(d.parent)}
        patch = str(REPO / "gui-container" / "patch_pyghidra_paths.py")
        for want in ("patched", "already patched"):
            r = subprocess.run([sys.executable, patch], capture_output=True, text=True, env=env)
            self.assertIn(want, r.stdout)
        probe = ("import pyghidra_mcp.mcp_tools as t\n"
                 "class C:\n    def import_binary_backgrounded(self, p): return p\n"
                 r"print(t.import_binary('J:\\GitHub\\a b.exe', C()))")
        r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                           env={**env, "RE_GUI_PATHMAP": "windows"})
        self.assertEqual(r.stdout.strip(), "/host/j/GitHub/a b.exe")
        r = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, env=env)
        self.assertEqual(r.stdout.strip(), r"J:\GitHub\a b.exe")   # macOS/Linux: unchanged


class BridgeGuiTest(unittest.TestCase):
    def test_gui_commands_are_registered(self):
        import control_bridge as cb
        for c in ("gui_status", "gui_start", "gui_stop", "gui_windows", "gui_raise", "gui_pin"):
            self.assertIn(c, cb.COMMANDS)
        with mock.patch.object(cb, "_docker_up", return_value=False):
            self.assertEqual(cb.cmd_gui_status({})["state"], "no-docker")


if __name__ == "__main__":
    unittest.main()


class RegistryTest(unittest.TestCase):
    """The finished image from ghcr.io: start() fetches it before it builds anything."""

    def test_hash_ignores_windows_line_endings(self):
        src = re_gui._source_dir()
        with tempfile.TemporaryDirectory() as t:
            crlf = Path(t) / "gui-container"
            crlf.mkdir()
            for n in re_gui.CONTEXT_FILES:
                (crlf / n).write_bytes((src / n).read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
            want = re_gui.context_hash()
            with mock.patch.object(re_gui, "_source_dir", return_value=crlf):
                self.assertEqual(re_gui.context_hash(), want)

    def _start(self, pulled: bool, env: dict | None = None):
        calls = []
        hashes = iter(["", "", "h"])
        with mock.patch.dict(os.environ, env or {}), \
             mock.patch.object(re_gui, "state", return_value="missing"), \
             mock.patch.object(re_gui, "context_hash", return_value="h"), \
             mock.patch.object(re_gui, "image_hash", side_effect=lambda: next(hashes, "h")), \
             mock.patch.object(re_gui, "pull", side_effect=lambda log: calls.append("pull") or pulled), \
             mock.patch.object(re_gui, "build", side_effect=lambda log: calls.append("build")), \
             mock.patch.object(re_gui, "_port_open", side_effect=[False, False, True]), \
             mock.patch.object(re_gui, "_run", return_value=subprocess.CompletedProcess([], 0, "", "")):
            re_gui.start(log=lambda *_: None)
        return calls

    def test_start_downloads_instead_of_building(self):
        self.assertEqual(self._start(pulled=True), ["pull"])

    def test_start_builds_when_the_download_fails(self):
        self.assertEqual(self._start(pulled=False), ["pull", "build"])

    def test_ci_always_builds_from_source(self):
        self.assertEqual(self._start(pulled=True, env={"RE_GUI_NO_PULL": "1"}), ["build"])

    def test_pull_asks_for_the_package_scope_when_access_is_denied(self):
        lines = []

        class P:
            def __init__(self, *a, **k):
                self.stdout = iter(["Error response from daemon: denied\n"])

            def wait(self):
                return 1
        with mock.patch.object(re_gui, "context_hash", return_value="h"), \
             mock.patch.object(re_gui.subprocess, "Popen", P), \
             mock.patch.object(re_gui, "_gh_login", return_value=False):
            self.assertFalse(re_gui.pull(log=lines.append))
        self.assertTrue(any("read:packages" in x for x in lines), lines)


class ArchTest(unittest.TestCase):
    """The image is built, fetched and run for the Docker engine's CPU: on Apple Silicon an
    arm64 image runs natively (an amd64 one only under emulation)."""

    def test_docker_engine_decides(self):
        for machine, want in (("aarch64", "arm64"), ("x86_64", "amd64"), ("arm64", "arm64")):
            with mock.patch.dict(os.environ, {"RE_GUI_ARCH": ""}), mock.patch.object(re_gui, "_ARCH", ""), \
                 mock.patch.object(re_gui, "_run", return_value=subprocess.CompletedProcess([], 0, machine + "\n", "")):
                self.assertEqual(re_gui.arch(), want, machine)

    def test_arm64_tag_platform_and_run_line(self):
        with mock.patch.dict(os.environ, {"RE_GUI_ARCH": "arm64"}), \
             mock.patch.object(re_gui, "context_hash", return_value="h"):
            self.assertEqual(re_gui.wanted(), "h-arm64")
            self.assertIn("--platform linux/arm64", " ".join(re_gui.run_args(win=False, home="/Users/rudi", uid="501:20")))
        with mock.patch.object(re_gui, "context_hash", return_value="h"):
            self.assertEqual(re_gui.wanted(), "h")   # amd64 keeps the tags it always had

    def test_amd64_image_on_arm_counts_as_outdated(self):
        with mock.patch.dict(os.environ, {"RE_GUI_ARCH": "arm64"}), \
             mock.patch.object(re_gui, "state", return_value="running"), \
             mock.patch.object(re_gui, "context_hash", return_value="h"), \
             mock.patch.object(re_gui, "image_hash", return_value="h"), \
             mock.patch.object(re_gui, "container_hash", return_value="h"), \
             mock.patch.object(re_gui, "_port_open", return_value=True):
            self.assertTrue(re_gui.status()["outdated"])

    def test_release_assets_per_cpu(self):
        import re as _re
        names = {"WerWolv/ImHex": ["imhex-1.38.1-Ubuntu-24.04-x86_64.deb", "imhex-1.38.1-x86_64.AppImage",
                                   "imhex-1.38.1-arm64.AppImage", "imhex-1.38.1-macOS-arm64.dmg"],
                 "horsicq/DIE-engine": ["die_4.0.0_noble_amd64.deb", "Detect_It_Easy-4.0.0-x86_64.AppImage",
                                        "die_4.0.0_noble_arm64.deb", "die_4.0.0_mac_arm64_qt6.dmg"]}

        def pick(repo, rx):
            for alt in rx.split(" || "):
                hit = next((n for n in names[repo] if _re.search(alt, n)), None)
                if hit:
                    return hit
        got = {a: {k: pick(repo, rx) for k, (repo, _t, rx) in v.items()} for a, v in re_gui.ASSETS.items()}
        self.assertEqual(got["arm64"], {"IMHEX_URL": "imhex-1.38.1-arm64.AppImage", "DIE_URL": "die_4.0.0_noble_arm64.deb"})
        self.assertEqual(got["amd64"]["IMHEX_URL"], "imhex-1.38.1-Ubuntu-24.04-x86_64.deb")
        self.assertNotIn("arm64", got["amd64"]["DIE_URL"])


class OldContainerTest(unittest.TestCase):
    """After a pull the container may still run the old image: start replaces it, status says so."""

    def _env(self, st, running_hash, rm_ok=True):
        calls = []

        def run(args, timeout=30, **kw):
            calls.append(args[:3])
            if args[:3] == ["docker", "rm", "-f"]:
                return subprocess.CompletedProcess(args, 0 if rm_ok else 1, "", "" if rm_ok else "did not receive an exit event")
            return subprocess.CompletedProcess(args, 0, "", "")
        return calls, [mock.patch.object(re_gui, "state", return_value=st),
                       mock.patch.object(re_gui, "context_hash", return_value="new"),
                       mock.patch.object(re_gui, "image_hash", return_value="new"),
                       mock.patch.object(re_gui, "container_hash", return_value=running_hash),
                       mock.patch.object(re_gui, "_port_open", side_effect=[False, False, True]),
                       mock.patch.object(re_gui, "_run", side_effect=run)]

    def test_running_old_image_is_replaced(self):
        calls, patches = self._env("running", "old")
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            self.assertTrue(re_gui.start(log=lambda *_: None).startswith("gestartet"))
        self.assertIn(["docker", "rm", "-f"], calls)

    def test_running_current_image_stays(self):
        calls, patches = self._env("running", "new")
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            self.assertEqual(re_gui.start(log=lambda *_: None), "läuft schon")
        self.assertNotIn(["docker", "rm", "-f"], calls)

    def test_stuck_container_says_restart_docker(self):
        calls, patches = self._env("running", "old", rm_ok=False)
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            with self.assertRaisesRegex(RuntimeError, "Docker Desktop neu starten"):
                re_gui.start(log=lambda *_: None)

    def test_status_outdated_when_the_container_runs_an_old_image(self):
        with mock.patch.object(re_gui, "state", return_value="running"), \
             mock.patch.object(re_gui, "context_hash", return_value="new"), \
             mock.patch.object(re_gui, "image_hash", return_value="new"), \
             mock.patch.object(re_gui, "container_hash", return_value="old"), \
             mock.patch.object(re_gui, "_port_open", return_value=True):
            self.assertTrue(re_gui.status()["outdated"])
