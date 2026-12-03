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

The skill is fetched from raw.githubusercontent.com and installed only when every file
matches the SHA-256 in `skill-manifest.txt` (reviewed 2026-12-03, v2.2.9). To take a newer
version, review it and regenerate the manifest:
`cd <skill dir> && find . -type f | sed 's|^./||' | sort | xargs sha256sum`.

## Windows

```powershell
powershell -ExecutionPolicy Bypass -File install-windows.ps1
```

Everything goes to `%USERPROFILE%\re-env`, no admin rights needed. Existing MCP entries
with the same names (`ghidra`, `ghidra-live`) are kept; pass `-Force` to replace them.
`-SkipGui` installs only what Claude needs.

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
