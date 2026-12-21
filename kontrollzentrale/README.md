# Kontrollzentrale

One window for the whole reverse-engineering suite, on Windows and macOS. It replaces the
RE Start console as the place you work from; RE Start itself stays and does the work
underneath.

```
┌ Kontrollzentrale ─ host ─ [#6 spool-0.2.3 … ▾] ───────────── Suite prüfen  Neue Analyse ⚙ ┐
│ Suite        │ ‹ › ⟳ Übersicht Lauf Findings Freigaben Agenten │ Tool-Monitor  Auto Ghidra … │
│ Aktueller    │                                                 │ ┌─────────────────────────┐ │
│  Lauf        │            ARTEX console (embedded)             │ │ live window of the tool │ │
│ Gerade       │                                                 │ │ an agent works in       │ │
│ Agenten      │                                                 │ └─────────────────────────┘ │
│ Freigaben    │                                                 │ Agenten RE-Protokoll …      │
│ Findings     │                                                 │ live terminal               │
└──────────────┴─────────────────────────────────────────────────┴─────────────────────────────┘
```

All three columns and the monitor/terminal split can be dragged (double-click resets);
the window can be moved and resized and everything follows. Sizes are remembered.

## Install and start

Built on the machine itself by the re-env installers (so macOS sets no quarantine flag and
opens it without the Gatekeeper dialog). Needs Node.js; the scripts install it if missing
(Homebrew / winget).

| | macOS | Windows |
|---|---|---|
| Install / update | `bash kontrollzentrale/install-macos.sh` (also run by `install-macos.sh`) | `powershell -ExecutionPolicy Bypass -File kontrollzentrale\install-windows.ps1` (also run by `install-windows.ps1`) |
| Installed to | `~/Applications/Kontrollzentrale.app`, link on the desktop | `%LOCALAPPDATA%\Programs\Kontrollzentrale`, shortcuts on the desktop and in the Start menu |
| Start | double-click **Kontrollzentrale** | double-click **Kontrollzentrale** |

The scripts rebuild only when the app's sources changed (stamp
`~/re-env/versions-kontrollzentrale.txt`); `--force` / `-Force` rebuilds anyway, `--open` /
`-Open` starts it afterwards. The nightly update runs the installer, so a merged change is
built the next morning (an open app is closed for that).

Ready-made builds: every CI run of the workflow **Kontrollzentrale** uploads
`Kontrollzentrale-macOS` (DMG and ZIP for Apple Silicon and Intel, ad hoc signed) and
`Kontrollzentrale-Windows` (installer and ZIP). Downloaded, macOS quarantines the app: open it
once with right-click, Open (or System Settings, Privacy & Security, "Open Anyway"), or
`xattr -dr com.apple.quarantine /Applications/Kontrollzentrale.app`.

**macOS, first start:** the tool monitor needs **Screen Recording** (System Settings, Privacy &
Security). macOS asks the first time; allow it and start the app again. Working inside a
tool from the monitor (docking) also needs **Accessibility**, asked at the first click.
`install-macos.sh` signs the app with a self-signed certificate it creates once in the login
keychain ("Kontrollzentrale Local Signing", never leaves the Mac; macOS may ask once whether
codesign may use the key: "Immer erlauben"). With that stable signature both permissions
survive rebuilds; ad hoc signed builds (the CI's DMG) are a new app for macOS each time. The
first stable build clears the old permission entries once (`tccutil reset`), so allow both
once more after it.

## What it does

- **At start** it checks the suite and starts what is missing, like RE Start: Docker, ARTEX,
  the Claude launcher, re-tools (self-test), Ghidra Live, on Windows the workspace sandbox.
  "Suite prüfen" does it again. The RE-Protokoll window is not opened: its log is in the app.
- **Neue Analyse** or drag & drop anywhere in the window: files, several files, a folder
  (its files, programs first; up to 150), links. The form has every RE Start question:
  goal, mode (static, dynamic, auto; websites passive, active, auto), model, effort, own
  program (trusted list, its own servers, automatic approval of uncritical servers), earlier
  runs of the same program (shown, reuse on or off), website authorization (required) and
  extra scope. Several files: one analysis with a main file and the others next to it in
  the task folder, or one analysis per file. A link to a file (`.exe`, `.dmg`, `.zip`, …)
  can be downloaded to `~/re-env/downloads/<date>/` and analysed as a file; it is never run.
  Meta/Instagram hosts are refused, as in RE Start.
- **Modelle** (sidebar, API mode): which model Main, Planner, Worker, Goals and the Side Quests
  of the current task used last, the backup model in violet with "BACKUP", a banner and a
  status bar cell "BACKUP aktiv: <model> (<agents>)" with since when and why, and a toast plus
  a system notification when ARTEX's failover switches to the backup or back (also in
  "Gerade" and the RE-Protokoll). Details: `docs/artex.md`, DeepSeek section.
- Each analysis runs `re_start.py` with the same options (`--no-browser`, and
  `--no-preflight` when the suite was checked in the last 20 minutes). Its output is in the
  terminal **Analysen**, and it keeps watching the task (restarts what falls over) while the
  app is open. The console jumps to the new task as soon as ARTEX created it.
- **ARTEX console** in the middle: the real console in an embedded browser view (its login is
  kept in the app). Only ARTEX's own address loads there; other links open in your default
  browser. "Im Browser" opens the current page there.
- **Tool monitor**: live picture of Ghidra Live, ImHex and Detect It Easy (macOS) or Ghidra
  Live and the Windows Sandbox window with DIE, ImHex, x64dbg, Procmon (Windows). "Automatisch"
  follows the tool an agent uses: an amber frame and "LIVE" mark it, with the function,
  address or selected bytes. A tool can be pinned with its button, one exact window with its
  thumbnail (Ghidra: the CodeBrowser is preferred over the project window).
  **Click into the picture to work in the tool**: the real window is laid exactly over the
  monitor area and brought to the front (docked, "angedockt"). It moves and resizes with the
  app and the splitters. Clicking elsewhere in the app puts it behind the app again, the
  monitor keeps showing it live; another click into the picture brings it back. **Lösen** puts
  it back where it was; docking another window does the same for the one before.
  macOS: needs **Accessibility** for the Kontrollzentrale (asked at the first click; System
  Settings, Privacy & Security, Accessibility) and lets macOS ask once whether the app may
  control "System Events" (Automation). Windows: no permission needed (the Sandbox window is
  docked as a whole). Code: `src/dock.js` (macOS: System Events via osascript; Windows: a
  PowerShell helper with user32 SetWindowPos). **Fenster öffnen** still raises the window
  where it is.
- **Tools in the app (tool container)**: with Docker running, Ghidra Live, ImHex and Detect
  It Easy run in a Linux container (`re_gui.py`, `gui-container/`) and the monitor *is* their
  screen: click, type and scroll in them right there, no external window, no Screen
  Recording or Accessibility needed. Every tool window fills the screen, the screen takes
  the size of the monitor, the channel buttons switch tools (a tool that is not open yet
  opens), the list under the picture picks one of several Ghidra windows. The agents work in
  the same tools: Ghidra Live in the container is the MCP server `ghidra-live`
  (127.0.0.1:8765, as before), ghidra_follow.py moves it to what they read, a hexdump selects
  the bytes in ImHex, re-tools calls open the file in DIE. A tool you pinned stays in front
  (the hooks open files but do not switch, `~/re-env/gui-pin`). The first time, "Tools in die
  App holen" downloads the finished image (about 2 GB, output in the terminal Analysen);
  after that the container starts with the app. There are two images, one per CPU of the
  Docker engine: amd64 for PCs and arm64 for Apple Silicon, where it runs natively instead
  of under x86_64 emulation (on ARM the image builds Ghidra's native decompiler from the
  sources in the release zip). CI builds each on a GitHub runner of that CPU (with
  self-hosted runners only amd64; a Mac then builds its arm64 image itself) and uploads it
  after every merge to `ghcr.io/mrspock222/re-env-gui:<hash of gui-container/>` (amd64) and
  `:<hash>-arm64` (private); `RE_GUI_ARCH=amd64|arm64` overrides the choice. The
  download uses the GitHub CLI's login and needs the package scope once:
  `gh auth refresh -h github.com -s read:packages`. Without access, or when the server has
  not built these files yet, the app builds the image itself (10 to 20 minutes). Files: your home folder is mounted read-only at the same
  path (Windows: every drive read-only at `/host/<letter>`, Ghidra's import translates
  `C:\...` paths); files elsewhere are copied to `~/re-env/gui-share`. Ghidra's project is
  `~/re-env/ghidra-live-container`, tool settings stay in the Docker volume
  `re-env-gui-home`. The host's Ghidra Live must not run at the same time (same port): the desktop launcher "Ghidra Live (Claude)" checks with `re_gui.py host-check` and then only points to the container's screen; once the image exists, the suite check (`re_start.py`) starts Ghidra Live in the container instead of the desktop launcher.
  Windows-only tools (x64dbg, Procmon in the Windows Sandbox) stay real windows (docking).
  By hand: `python re_gui.py pull|build|start|stop|status|windows|show imhex FILE --select 0 63`.
  **Groß** lays the monitor over the whole app (Esc makes it small again).
- **Terminals**: Agenten (every planner and worker run live: tool calls, results, text;
  click an agent in the sidebar to see only its run), RE-Protokoll, Analysen, Launcher,
  Ghidra (follow log). Filter field, auto-scroll, "Neue Zeilen" when you scrolled up.
- **Sidebar**: suite status, current run (status, goals, findings by severity, folder, mark
  done), "Gerade" (the newest agent actions and notes), agents at work, approvals waiting for
  you (button to the console's approvals page), findings (click opens it in the console).

While the app runs, tools are not pulled in front of it: the hooks (`workspace.py`,
`re-focus.sh`) see `~/re-env/kz-embed` (rewritten every 20 s, removed on quit) and open the
tools behind the app; the monitor shows them. Settings: "Im Tool-Monitor zeigen" off brings
back the old behaviour.

**ARTEX on another computer** (settings): address and console password of that ARTEX. ARTEX
listens on 127.0.0.1 only, so use an SSH tunnel (`ssh -N -L 8788:127.0.0.1:8787 user@pc`,
address `http://127.0.0.1:8788`). Then the app shows that console, its status, runs and
findings; analyses are started on the computer where ARTEX runs.

## How it is built

| File | Role |
|---|---|
| `src/main.js` | window, webview guard, IPC, starts the bridge, log tails, analyses, window capture, downloads |
| `src/bridge.js` + `../control_bridge.py` | JSON lines to Python: status, preflight, tasks, task, history, inspect, complete, show, profiles. Uses `re_start.py`'s own functions |
| `src/tails.js` | follows `claude-live.log`, the launcher and follow logs, `logs/focus.jsonl` and `artex-claude/runs/*/stream.jsonl` + `run.json` |
| `src/jobs.js` | form → `re_start.py` command lines (every rule stays in `re_start.py`) |
| `src/windows.js` | which captured window is which tool |
| `src/renderer/` | the page (plain JS/CSS, IBM Plex fonts under OFL), `mock.js` = stand-in API for the browser preview and UI tests |

Data the app reads, all under `~/re-env`: `claude-live.log`, `logs/artex-claude-launcher.log`,
`logs/ghidra-follow.log`, `logs/focus.jsonl` (written by `workspace.py`, `re-focus.sh`,
`ghidra_follow.py`), `artex-claude/runs/<run>/` (artex-claude launcher), and ARTEX's API
through the bridge (password from `artex/.claude-mcp`, never shown). App settings:
`settings.json` in the app's user data folder (remote password encrypted with the OS keychain).

## Develop and test

```bash
cd kontrollzentrale
npm ci
npm start                  # the app from the sources (uses ~/re-env)
npm test                   # logic (Node)
python -m unittest discover tests/python   # suite side (bridge, re_start --with, embed/focus)
npm run test:ui            # the page in Chromium with mock.js, 1080-2560 px, screenshots in test-results/
npm run test:electron      # the real app against a stand-in ~/re-env (KZ_APP=<binary> for a packaged one)
```

Browser preview without Electron: open `src/renderer/index.html?scene=busy&platform=windows`
(`scene=empty|down`, `platform=macos|windows`).

CI (`.github/workflows/kontrollzentrale.yml`) runs on GitHub's own runners: the repository
is public, so they cost nothing, and code from pull requests never runs on a machine of
ours. There: logic, Python and UI tests, the packaged Linux app and the sources started under
Xvfb with Playwright, the tool container (built, driven, and after a merge uploaded to
ghcr.io), and the build and app test on macOS and Windows (the Windows installer is built
there natively; the Wine build in Docker only runs on self-hosted runners).

Self-hosted runners (until Dec 2026, while the repository was private) are off. Do not use
them for a public repository: anyone's pull request could run code on that machine. Only for
a private copy: repository variable `KZ_RUNNERS=self-hosted` (Settings > Secrets and
variables > Actions > Variables) moves the Linux jobs there. Set up such a server once
(Debian/Ubuntu, normal user with sudo):

```bash
git clone https://github.com/MrSpock222/re-env && cd re-env
bash kontrollzentrale/ci/setup-runner-linux.sh --with-docker
```

It installs git, Python, Xvfb and the libraries Electron needs (plus Docker with
`--with-docker`), downloads the current runner to `~/actions-runner-re-env`, registers it
(token from `gh` if signed in, else pasted from repo Settings > Actions > Runners > New
self-hosted runner) and starts it as a systemd service. `--remove` unregisters it. The runner
only takes jobs of this private repository. While the server is off, jobs wait (up to 24 h).

Local runs on the server or any Linux box: `KZ_NO_SANDBOX=1 xvfb-run -a npm run test:electron`
(`--no-sandbox` because Ubuntu 24.04 blocks Chromium's user-namespace sandbox for unpacked
Electron). What CI cannot show: the capture of real tool windows, the macOS permission flow,
the embedded console against a running ARTEX, and Windows Sandbox.
