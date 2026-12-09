# re-env: reverse-engineering toolbox for Claude

**re-env gives an LLM agent (Claude Code) reliable, reproducible access to standard binary
and malware analysis tools over MCP**: Ghidra, capa, FLOSS, YARA, LIEF, radare2 and Detect It
Easy. The same environment installs and updates itself on Linux (cloud), Windows and macOS.
It is meant for analysing files you are allowed to examine: your own builds, malware samples
and CTF challenges.

### Engineering highlights

- **Tool access for agents:** Python MCP servers (`re_mcp.py`, `ghidra_mcp.py`,
  `artex_mcp.py`) expose the analysis tools to Claude, with a live log of every tool call.
- **Self-checking updates:** a nightly job takes newer package versions only within pinned
  major versions. `mcp_check.py` then starts each MCP server and waits for an `initialize`
  answer, and the last working set is restored if the check fails.
- **Supply-chain checks:** Ghidra is installed only with its published SHA-256. Third-party
  skill files must match a reviewed hash manifest, and Docker base images are pinned by
  digest.
- **One setup, three platforms:** a cloud setup script that never blocks the session, plus
  installers for Windows (PowerShell, no admin rights) and macOS that can be run again
  safely and repair older installs.
- **Desktop control app and CI:** an Electron app (*Kontrollzentrale*) with unit, Python and
  Playwright UI tests. GitHub Actions runs them on a self-hosted Linux runner, starts the real
  app under Xvfb and builds the Windows version in Docker.

The same set of analysis tools, reachable by Claude over MCP, in three places:

| | Cloud (Claude Code on the web) | Windows | macOS |
|---|---|---|---|
| Installer | `cloud-setup.sh` (environment setup script) | `install-windows.ps1` | `install-macos.sh` |
| Ghidra 12.2 + pyghidra-mcp (MCP `ghidra`) | yes (headless) | yes | yes (decompiler built locally) |
| Live mode: Ghidra window Claude drives (MCP `ghidra-live`) | no screen | desktop launcher | desktop launcher |
| Skill `reverse-engineering` ([EncidXVII](https://github.com/EncidXVII/claude-reverse-engineering-skill), Apache-2.0, pinned via `skill-manifest.txt`) | yes | yes | yes |
| `re-tools` MCP (DIE, capa, FLOSS, YARA, LIEF, radare2, strings, entropy, embedded files, build compare) | CLIs instead (`diec`, `capa`, `floss`, `yara`, `r2`, ...) | yes | yes |
| Live log of every `re-tools` call | - | desktop launcher | desktop launcher |
| capa rules | only if provided via `-r` (GitHub archives are blocked) | yes | yes |
| radare2 | 5.5 (apt) | latest | latest + `r2mcp` (MCP `radare2`) |
| GUI / dynamic tools | gdb, strace, ltrace, qemu-user, Frida, UPX, wabt | DIE, x64dbg, ImHex, Process Monitor, Process Explorer, Frida | DIE, ImHex, lldb (Xcode), Frida |

## Cloud

The cloud environment "Reverse Engineering" uses `cloud-setup.sh` as its setup script
(copy of this file, stored in the environment settings). With this repository attached
to the environment, every session there also has the Windows and macOS installers.

`cloud-setup.sh` is the setup script of the cloud environment "Reverse Engineering".
It is self-contained (no repository needed, so the environment works for any project),
runs as root before each new session (about a minute) and never blocks the session.
GitHub downloads are blocked in the cloud, so Ghidra comes from the pinned Docker Hub
layer of `blacktop/ghidra:12.2.0`; every file it shares with the official release zip
was checked to be byte-identical (2026-12-03), and the build leftovers are skipped.

The skill is fetched from raw.githubusercontent.com at a fixed commit and installed only
when every file matches the SHA-256 in `skill-manifest.txt` (reviewed 2026-12-08, v2.2.10,
commit `c0bc5dd`). To take a newer version, review its diff, set the commit in
`install-windows.ps1`, `install-macos.sh` and `cloud-setup.sh`, and regenerate the manifest:
`cd <skill dir> && find . -type f | sed 's|^./||' | sort | xargs sha256sum`.
The nightly updates install it once the change is merged.

## Windows

```powershell
powershell -ExecutionPolicy Bypass -File install-windows.ps1
```

Everything goes to `%USERPROFILE%\re-env`, no admin rights needed. Existing MCP entries
with the same names (`ghidra`, `ghidra-live`) are kept; pass `-Force` to replace them.
`-SkipGui` installs only what Claude needs.

## Updates (Windows and macOS)

```powershell
powershell -ExecutionPolicy Bypass -File update-windows.ps1 -Register   # daily 04:00, Task Scheduler
```

```bash
bash update-macos.sh --register                                         # daily 04:00, launchd
```

Each run pulls this repository, then runs the installer with `-Update` / `--update`, then
updates ARTEX (if installed and Docker runs). Logs: `~/re-env/logs`. A run missed while the
computer was off or asleep starts when it is back. `-At 05:30` / `--at 05:30` changes the
time, `-Unregister` / `--unregister` removes the job, and running the script by hand updates
right away.

What the update does:

| Part | How |
|---|---|
| Ghidra | latest release, only with the SHA-256 published in its release notes; skipped while Ghidra or pyghidra-mcp runs (a Claude Code session), retried next run. macOS rebuilds the decompiler. |
| Python tools | newest release within the major version of each pin in `requirements.txt` (0.x: same minor). `mcp_check.py` then starts `re_mcp.py` and asks for an MCP `initialize` answer; if that or `pyghidra-mcp --help` fails, the pinned set goes back in. (mcp 2.0 removed `FastMCP`, which is why majors are not taken blindly.) |
| capa rules + FLIRT signatures | the tag matching the installed capa |
| GUI tools | Windows: DIE, x64dbg, radare2, ImHex, Process Monitor/Explorer; macOS: Homebrew packages, DIE, ImHex, r2mcp. Replaced when the latest release differs from `versions.txt`. On Windows a tool that is open stays at its version until the next run. |
| Skill | stays pinned to the reviewed commit; a manifest change merged here is installed by the next run |
| ARTEX | artex-claude: newest upstream release merged by `claude/update.py`, last working build kept on a conflict; upstream engine: latest release. See below |
| Claude Code instructions | `claude_md.py` writes `claude-global.md` into `~/.claude/CLAUDE.md` between `<!-- re-env:begin -->` / `<!-- re-env:end -->` markers, so every project on the machine knows the environment (RE Start, modes, profiles, server approval, trusted list, workspace and Ghidra live view, reuse of earlier runs, Mark done, merge rules). The rest of the file stays; backup `CLAUDE.md.re-env.bak`. Change the text in `claude-global.md`, not in CLAUDE.md. Off: create `~/re-env/claude-md-off`. |

## ARTEX

[ARTEX](https://github.com/BaaRai/ARTEX) (AGPL-3.0) is a self-hosted AI penetration-testing
console (Go, Docker Compose, PostgreSQL). Use it only against systems you own or are allowed
in writing to test. Needs Docker Desktop.

```powershell
powershell -ExecutionPolicy Bypass -File artex.ps1      # Windows
```

```bash
bash artex.sh                                           # macOS
```

By default this installs **artex-claude**, our private fork
[MrSpock222/artex-claude](https://github.com/MrSpock222/artex-claude): ARTEX with Claude Code
as its engine and no LLM API. ARTEX keeps its own prompts, planner, workers, tools, guards,
approvals, graph, findings and reports; every agent run is worked by Claude Code on this
computer. How it works is in the fork's `claude/README.md`.

The script clones the fork to `~/re-env/artex` (an existing ARTEX checkout is switched over;
`.env`, the database and all data stay), writes `.env` once (random database password and
runner token), merges a new upstream ARTEX release if there is one, builds all images from the
checkout and starts ARTEX with `ARTEX_ENGINE=claude-code`, the Docker Desktop overlay and the
Ghidra sidecar. On a fresh install it prints the one-time setup token: open
<http://localhost:8787> (bound to 127.0.0.1 only), enter the token and choose the console
password. Then connect Claude Code once (next section). From then on:

- **Start a task in the ARTEX console** and the Claude Code launcher picks up every agent run
  (goal decomposition, planner, workers, chat, reporter) and starts one headless Claude Code
  process per run with ARTEX's own system prompt and launch message. Several runs work in
  parallel, like ARTEX's own subagents.
- ARTEX tools (Bash in the sandbox, facts, findings, ...) run inside ARTEX with its guards and
  approvals. The re-env tools on this computer (re-tools, Ghidra Live) are available too.
  Every call, from both, and Claude's notes show live in the console.
- The launcher runs hidden: Windows scheduled task **re-env ARTEX Claude launcher** (at
  logon), macOS LaunchAgent `com.re-env.artex-claude-launcher`. Log:
  `~/re-env/logs/artex-claude-launcher.log`; per-run prompt, MCP config and transcript:
  `~/re-env/artex-claude/runs/`. Settings (environment): `ARTEX_CLAUDE_MAX` (parallel runs,
  default 4), `ARTEX_CLAUDE_MODEL`, `ARTEX_CLAUDE_HOST_MCP` (default `re-tools,ghidra-live`).
- **Updates:** the nightly re-env update runs the script again. `claude/update.py` merges the
  newest upstream release, runs the engine tests in Docker, rebuilds and restarts. On a merge
  conflict, a failed test or build, or a failed health check it keeps or restores the last
  working build (images tagged `:previous`). State: `~/re-env/artex-claude/update-state.json`,
  log: `~/re-env/logs/artex-claude-update.log`.

`-Stop` / `--stop` stops the stack and the launcher. `-Engine upstream` / `--engine upstream`
switches back to the original ARTEX release (prebuilt GHCR images); its agents then need an
LLM profile (API key) under **System, LLM**. The choice is remembered in
`~/re-env/artex-claude/engine`.

On Docker Desktop the original desktop overlay breaks sandbox Bash (`chdir to cwd
("/workspace/i<N>") ... no such file`): ARTEX creates run directories in a volume while the
runner mounts the host `./data/tasks` into the workers. artex-claude mounts the host folder
into ARTEX as well.

### Claude Code drives ARTEX (MCP server `artex`)

The ARTEX script also registers `artex_mcp.py` as the Claude Code MCP server `artex`. After
you set the console password, connect it once:

```powershell
powershell -ExecutionPolicy Bypass -File artex.ps1 -ConnectClaude   # Windows
```

```bash
bash artex.sh --connect-claude                                       # macOS
```

It asks for the password (hidden), checks it against ARTEX and stores it in
`~/re-env/artex/.claude-mcp`, readable by you only, and starts the launcher, which uses the
same file. Restart Claude Code. Tools: `status`, `list_tasks`, `get_task`, `create_task`
(with scope), `add_scope`, `control_task`, `chat_with_task`, `list_findings`, `get_finding`,
`update_finding`, `get_report`, `pending_approvals`, `decide_approval`, `list_traffic`,
`get_exchange`, `send_request` (sent by ARTEX and recorded in its traffic log).

The Claude subscription is never used as an API for ARTEX: ARTEX hands each whole agent run
to Claude Code, which runs its own agent loop locally and calls ARTEX's tools; there is no
turn-by-turn proxying of the model.

Reviewed 2026-12-08 (v0.7.1): install and update scripts download only from GitHub, Docker
and the Go/Node sites (`get.docker.com` only on Linux); base images are pinned by digest.
The runner container mounts the Docker socket to start the per-task sandboxes, so ARTEX
has full control of Docker Desktop's VM: keep other sensitive containers off that engine.
Sandbox containers have fixed names (`artex-worker-<task>`), so run only one ARTEX stack on
a Docker engine.

## macOS

```bash
bash install-macos.sh
```

Needs Homebrew and the Xcode Command Line Tools (`xcode-select --install`); everything
else goes to `~/re-env`. Options: `--no-gui`, `--force`. Running it again is safe and
repairs an older install (app registration, MCP entries that changed).

- **Apps:** Detect It Easy and ImHex land in `~/re-env/apps` (`die.app`, `ImHex.app`),
  taken from their GitHub release DMGs. The Homebrew ImHex cask is not used because
  Gatekeeper blocks it.
- **Detect It Easy on Apple Silicon:** `die-python` has no arm64 build, so it is skipped
  there (marker in `requirements.txt`) and the `re-tools` DIE scan calls `diec` from
  `die.app` instead (or `$DIEC`).
- **MCP `ghidra`:** starts through `ghidra_mcp.py`. A Ghidra project can be open in one
  process only; when a second Claude Code session (or a server left over from a session
  that crashed) holds `my_project`, the wrapper stops the leftover or uses `my_project-2`,
  `-3`, ... instead of failing with "Unable to lock project". Check for leftovers with
  `pgrep -fl pyghidra-mcp`.

## Kontrollzentrale (the app)

**Kontrollzentrale** on the desktop (Windows and macOS) is one window for everything below:
drag files, folders or links into it, answer the RE Start questions in a form, and watch the
ARTEX console (embedded in the middle), the tools (live picture of Ghidra Live, ImHex, Detect
It Easy, the Windows Sandbox, with the one an agent works in marked), the live terminals
(agent runs, RE-Protokoll, analyses, launcher) and the status of the suite, the run, its
agents, approvals and findings. It checks and starts the suite when it opens and starts
analyses through `re_start.py`, so every rule below applies unchanged. The installers build
it on the machine (`kontrollzentrale/install-macos.sh`, `kontrollzentrale\install-windows.ps1`).
With Docker, Ghidra Live, ImHex and Detect It Easy can run in a Linux container whose screen
is the tool monitor, so you work in them inside the app and the agents drive the same tools
(`re_gui.py`, `gui-container/`; the first start downloads the image the CI server built). Without it, macOS asks once
for Screen Recording (for the live picture). Details, build and tests:
[kontrollzentrale/README.md](kontrollzentrale/README.md).

## Live mode

1. Double-click **Ghidra Live (Claude)** on the desktop. Ghidra opens with the project
   `Live` and serves MCP on `127.0.0.1:8765`.
2. Double-click **Claude RE-Protokoll** to watch every `re-tools` call and Claude's notes.
3. In Claude Code, the `ghidra-live` tools (`open_program_in_gui`, `goto`, ...) move the
   Ghidra window while you watch.

### RE Start: everything ready, then analyse

**RE Start (Claude)** on the desktop (or `python ~/re-env/re_start.py`) checks the whole
suite and starts what is missing, in this order: Docker (Docker Desktop), ARTEX (its compose
stack), the artex-claude launcher, re-tools (MCP self-test), Ghidra Live, the workspace
window (Windows) and the re-tools log window.

- `re_start.py FILE` (Windows: drop the file on the icon; macOS: type its path) then creates
  an ARTEX task for a static analysis of FILE, copies FILE into the task's sandbox folder
  and stays in the middle: every 30 s it checks Docker, ARTEX, the launcher and Ghidra Live
  again and restarts what fell over, and it prints progress, each new finding and the end.
  Started from the icon it asks for the task (what to find out), the mode, the model and the
  effort; Enter keeps the default. Options instead of the questions: `--goal TEXT`,
  `--mode static|dynamic|auto` (dynamic: the file may run, but only in ARTEX's sandbox
  container or the offline Windows Sandbox with x64dbg / Procmon, never on the host; auto:
  the agents start static and switch on dynamic runs or sandbox network themselves when the
  goal needs them, within the same limits, and record why), `--model
  opus|sonnet|mythos|haiku|<id>`, `--effort low|medium|high|xhigh|max`, `--name TEXT`, `--own`
  (your own program: put it on the workspace trusted list), `--no-watch`; `--watch TASK_ID`
  follows a task that is already running; `--complete TASK_ID` marks a task done by hand
  (e.g. a paused one whose remaining goals no longer matter; every result stays, its coverage
  stays marked incomplete; in the console: the task's "Mark done" button). When a task starts (and with `--watch`) RE Start
  opens its page in the ARTEX console in your default browser (Windows and macOS;
  `--no-browser` turns that off).
- Your own program with `dynamic` or `auto`: the agents may also contact the program's own
  servers (update, release, download hosts) read-only, e.g. to download the newest
  installer into the task folder (`~/re-env/artex/data/tasks/<id>/downloads`). You do not
  need to know the servers: the agents find them in the program. Hosts you name anyway
  (`--scope`, or when RE Start asks; Enter = none) are allowed at once. Every other new host
  goes through the target gate: uncritical ones are approved automatically by the
  artex-claude launcher (default, `--no-auto-approve` turns it off), the rest waits for you
  in the ARTEX console (Approvals), and RE Start prints both live. Uncritical = the host or
  its domain is written in the program file itself, port 443/80, a read-only GET/HEAD or
  plain curl/wget download without body, cookies or credentials, low ARTEX risk, and no
  social network, sign-in, payment, AI, analytics/telemetry or paste/tunnel service (a
  download redirect from such a host to a known CDN such as objects.githubusercontent.com
  counts too). Critical, so always your decision: IP addresses, internal names, other ports,
  hosts the program does not name, anything that sends data, and the sensitive services
  above. Details: artex-claude `claude/README.md`. Third-party services the program talks
  to (Meta/Instagram etc.) stay off limits, and tokens from the binary are never sent
  anywhere.
- Websites, web apps and APIs: `re_start.py URL` (or type the URL when RE Start asks). It
  asks you to confirm that you own the target or may test it (`--authorized`), then for the
  goal, `passive` (default: reconnaissance and reading only), `active` (real but
  non-destructive testing) or `auto` (starts passive, turns active testing on where needed), extra hosts for the scope (`--scope`), model and effort. The
  task's ARTEX scope is the URL's host plus those; ARTEX's egress proxy blocks every other
  host. Meta/Instagram hosts are refused.
- Model and effort are ARTEX LLM profiles ("Claude Code - Opus 5.5 - high", ...; RE Start
  creates a standard set, `--profiles` only that). The artex-claude launcher runs a task's
  agents with the model and effort of the task's profile, so in the ARTEX console you pick
  them in the task's LLM settings; there the mode goes into the task description.
- The agents pass results to each other through ARTEX (facts, findings, worker traces) and
  the shared Ghidra project; the launcher tells each run where its `/workspace` is on the
  host and when a tool is missing.
- Earlier runs are reused: RE Start looks for earlier ARTEX tasks of the same file (same
  SHA-256) or of another version of the same program (file name without version numbers and
  words like setup, x64, beta, patched; generic names such as `setup.exe` only match the
  same file), at most 8, newest first. It lists them with their findings and asks (Enter =
  yes); `--no-history` turns it off. The new task then inherits their facts, intents and
  findings read-only (ARTEX source tasks), gets their notes, scripts and patches in
  `/workspace/previous/<task id>/` (`FILES.txt` there lists every file of that run with its
  host path), and is told to reuse Ghidra Live's import of the same file. Where you see it:
  RE Start prints what it reuses and writes it to the RE-Protokoll window;
  `~/re-env/artex/data/tasks/<id>/previous/README.md` is the overview; the ARTEX task page
  shows "Builds on #<id>" and inherited findings carry "Source #<id> · read-only"; the
  agents announce what they take over with a live note "Aus früheren Läufen: ...", mark
  each later note that builds on it with `[Lauf #<id>]`, and the final report has a section
  "Aus früheren Läufen übernommen" (what was reused, whether it was re-checked, what is new).

### Workspace window (Windows)

One window on the right of the screen where the tools come up while Claude works, live and
interactive. Double-click **Workspace (Claude)** on the desktop (or `python
~/re-env/workspace.py start`): a Windows Sandbox opens on the right half of the main screen.
Resize or move it as you like; it is not moved again.

- When Claude calls a `re-tools` tool on a file, the file is copied into the sandbox and the
  matching tool opens with it, maximized and in front: Detect It Easy for `detect_it_easy`,
  `file_info`, `strings`, `capa`, ..., ImHex for `hexdump`. A Claude Code hook (added to
  `~/.claude/settings.json` by the installer) does this before each call, also for the runs
  of the ARTEX launcher. It only acts while the workspace is open.
- Live in ImHex: for `hexdump` ImHex selects exactly the bytes Claude reads and scrolls
  there (ImHex `--select`, forwarded to the running ImHex), so you see the same spot. The
  workspace agent keeps following a tool's window while it starts (ImHex shows a splash
  window first) and brings the real one to the front. ImHex in the sandbox gets seeded
  settings (no first-start wizard, no server contact, no pattern pop-up), so it opens
  straight into the file. On macOS a `hexdump` opens ImHex the same way (hook
  `workspace.py hook` for `mcp__re-tools__hexdump`).
- The host copies a newer `workspace-agent.ps1` into the sandbox share and the agent hands
  over to it by itself, so updates need no sandbox restart (from this version on).
- Every tool, at a glance (front = real window in front, maximized; no first-start dialogs):

  | Tool | Opens with | Live jump to what Claude works on |
  |---|---|---|
  | Ghidra Live (host, Win + Mac) | the imported program | yes: function/address of every Ghidra call, and of radare2 seeks (`pdf @ main`, `s 0x...`) when the file is in Ghidra |
  | ImHex (sandbox / Mac) | the file | yes: the bytes of every `hexdump` are selected |
  | Detect It Easy (sandbox / Mac) | the file | no: DIE has no way to be told a position from outside; it shows the file's overview |
  | x64dbg / x32dbg (sandbox) | the file, paused at start | no: Claude has no debugger control (only `show_window`), so there is nothing to follow |
  | Procmon (sandbox) | starts capturing, no filter dialog (`/Quiet`) | no position; it shows all activity |
  | Process Explorer (sandbox) | process list | no position |
  | Explorer (sandbox) | the folder of copied files | - |

  Procmon and Process Explorer show the Sysinternals licence dialog in every fresh
  sandbox. Accepting that licence is your call: after `python ~/re-env/workspace.py eula
  accept` they open without it (`eula decline` withdraws it).
- `ghidra-live` calls bring Ghidra Live (on the host, Claude drives it over MCP) to the front
  in the same spot as the sandbox window.
- `show_window` opens a tool on request: `die`, `imhex`, `x64dbg`, `x32dbg`, `procmon`,
  `procexp`, `explorer` in the sandbox, `ghidra` and `log` on the host. Opens the workspace
  if needed.
- Network is decided per step. The sandbox starts without network. A step that needs it
  (`show_window(..., network=True)` or `workspace.py show TOOL FILE --network`) gets it only
  for files on the trusted list, which only you fill, with your own files:
  `python ~/re-env/workspace.py trust FILE` (`untrust` removes one). Windows Sandbox cannot
  switch network while running, so the sandbox restarts (the open tools close), and starting
  with network clears the files copied in earlier: an unknown sample never meets the
  network. It goes offline again by itself: at once when an untrusted file comes in, and
  with the next step without network once 30 minutes have passed since the last network
  step (`RE_ENV_WS_NET_MINUTES`). By hand: `workspace.py net on|off`; `status` shows it.
- Ghidra Live runs on the host, not in the sandbox, on purpose: Claude drives it over MCP
  (port 8765), which the offline sandbox cannot reach, and it never runs the target.
- No printer, microphone or camera in the sandbox. Only the tool folders of
  `~/re-env` are mapped in, read-only, plus `~/re-env/workspace/share` (commands from the
  host and the copied files in `targets`). The tools are copied into the sandbox on first
  use, which takes a few seconds. Closing the window discards everything inside it.
- Needs the Windows feature **Windows Sandbox** (Windows Pro or Enterprise). Turn the hook
  off with `~/re-env/focus-off`, like on macOS.

Ghidra Live and pyghidra-mcp both open the Live project at start; at the same moment that
ended in "Project is Locked" and a GUI without a project. The installers patch the installed
pyghidra-mcp (`patch_pyghidra_gui.py`, again after every update) so Ghidra opens it first.

Ghidra Live is the real Ghidra GUI (CodeBrowser), not a headless Ghidra; the console window
"Ghidra Live (Claude)" next to it is only its server log. RE Start and the ARTEX launcher
start it, and on Windows and macOS it follows the agents: after every Ghidra Live call that
names a function or an address (decompile, xrefs, rename, comment, type, disassemble, call
graph) the PostToolUse hook `ghidra_follow.py` opens the program in the GUI if needed and
jumps the CodeBrowser there, so you see the function the agent is reading or changing, and
renames and comments appear live. It runs in the background and never slows a call down;
its log is `~/re-env/logs/ghidra-follow.log`. Off: create `~/re-env/follow-off` (or
`focus-off` for all window hooks). ARTEX's own Ghidra inside its container has no window;
the launcher tells the agents to use the shared Ghidra Live instead.

macOS has no Windows Sandbox: there the tools come to the front through `re-focus.sh`
(next section), and `workspace.py show die|imhex FILE` also places the tool on the right
half of the screen.

### Window in front (macOS)

Whatever Claude works in comes to the front, so you can watch it:

- Claude Code hooks (added to `~/.claude/settings.json` by the installer) run
  `~/re-env/re-focus.sh` before every `ghidra-live` call (raises Ghidra Live) and every
  `re-tools` call (raises the Claude RE-Protokoll window).
- The `re-tools` tool `show_window` raises or starts a window on request: `ghidra`, `log`,
  `die` or `imhex` (the last two open a file when given a path). The server tells Claude
  to use it when it switches tools.
- The first time, macOS asks whether your terminal may control "System Events" and
  "Terminal": allow both (System Settings > Privacy & Security > Automation).
- To stop the automatic focus: `touch ~/re-env/focus-off` (delete the file to turn it on
  again). The hooks then do nothing; `show_window` still works.

Restart Claude Code after installing so it picks up the MCP servers (`claude mcp list`).
