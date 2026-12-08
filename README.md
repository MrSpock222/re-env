# re-env: reverse-engineering toolbox for Claude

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
| ARTEX | latest release, see below |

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

The script clones the repository to `~/re-env/artex`, checks out the latest release tag,
writes `.env` once (random database password and runner token), runs the prebuilt GHCR
images of that release with the Docker Desktop overlay (named volumes, so the agent
isolation self-test passes) and prints the one-time setup token. Open
<http://localhost:8787> (bound to 127.0.0.1 only), enter the token, choose the console
password, and add an LLM API key under **System, LLM**. Running the script again updates
to the newest release; `-Stop` / `--stop` stops the stack.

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
`~/re-env/artex/.claude-mcp`, readable by you only. Restart Claude Code. Tools: `status`,
`list_tasks`, `get_task`, `create_task` (with scope), `add_scope`, `control_task`,
`chat_with_task`, `list_findings`, `get_finding`, `update_finding`, `get_report`,
`pending_approvals`, `decide_approval`, `list_traffic`, `get_exchange`, `send_request`
(sent by ARTEX and recorded in its traffic log).

This is the direction that works with a Claude subscription: Claude Code is the client and
ARTEX the tool. ARTEX's own autonomous agents still need an LLM profile in ARTEX (an
Anthropic API key, billed per use); a Claude subscription cannot serve as that backend.
Without a profile, Claude Code plans and tests itself and uses ARTEX for scope, approvals,
traffic recording, findings and reports.

Reviewed 2026-12-08 (v0.7.1): install and update scripts download only from GitHub, Docker
and the Go/Node sites (`get.docker.com` only on Linux); base images are pinned by digest.
The runner container mounts the Docker socket to start the per-task sandboxes, so ARTEX
has full control of Docker Desktop's VM: keep other sensitive containers off that engine.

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

## Live mode

1. Double-click **Ghidra Live (Claude)** on the desktop. Ghidra opens with the project
   `Live` and serves MCP on `127.0.0.1:8765`.
2. Double-click **Claude RE-Protokoll** to watch every `re-tools` call and Claude's notes.
3. In Claude Code, the `ghidra-live` tools (`open_program_in_gui`, `goto`, ...) move the
   Ghidra window while you watch.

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
