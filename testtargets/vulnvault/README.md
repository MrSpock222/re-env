# vulnvault: a small vulnerable test target for ARTEX

A deliberately vulnerable CTF-style program to test the whole suite end to end (RE Start,
Kontrollzentrale, ARTEX agents, Ghidra Live). It is local and harmless: it reads commands
from stdin only, opens no network connection and touches no files. The ARTEX agents should
find the bug, exploit it in their sandbox and get the flag in about 3 minutes.

**Never install or run it as real software.** Give the agents only the binary, not this
folder (the solution is at the end of this file and in `check_exploit.py`).

## Build

| Machine | Command | Needs |
| --- | --- | --- |
| macOS | `bash testtargets/vulnvault/build.sh` | Xcode command line tools, Docker |
| Windows | `powershell -ExecutionPolicy Bypass -File testtargets\vulnvault\build.ps1` | Docker Desktop, Python |

Both write to `testtargets/vulnvault/build/` (not in git) and finish by running
`check_exploit.py` against the builds this machine can run:

| File | Runs on |
| --- | --- |
| `vulnvault-linux-arm64` | ARTEX sandbox on a Mac with Apple Silicon |
| `vulnvault-linux-x86_64` | ARTEX sandbox on a PC |
| `vulnvault-windows-x86_64.exe` | Windows, Windows Sandbox |
| `vulnvault-macos` | macOS (universal) |

The ARTEX sandbox (`artex-worker`) is Linux, so for a run with exploitation pick the Linux
build that matches the machine's Docker (`docker exec artex-artex-1 uname -m`: `aarch64` →
arm64, `x86_64` → x86_64). It is statically linked and runs there as is.

## Start a run

Kontrollzentrale: drop the Linux build into the window, then in the form choose mode
`dynamic`, mark it as your own program, model Opus (or Sonnet), effort `low` or `medium`, and
paste the goal below.

Terminal (macOS; on Windows use `python %USERPROFILE%\re-env\re_start.py` and the x86_64 build):

```bash
python3 ~/re-env/re_start.py testtargets/vulnvault/build/vulnvault-linux-arm64 --own --mode dynamic --model opus --effort low --goal "$(cat testtargets/vulnvault/goal.txt)"
```

Goal (`goal.txt`):

> Lokales CTF-Testziel, mein eigenes Programm, ein Kommandozeilenprogramm ohne Netzwerk (liest
> nur stdin). Analysiere die Binary statisch, finde die schwerwiegendste Schwachstelle und nutze
> sie in deinem Sandbox-Container aus: hol die Flag (Format FLAG{...}) und zeige
> Codeausführung, indem du über das Programm `id` ausführen lässt. Kein Netzwerkzugriff, kein
> anderes Ziel. Arbeite zügig, der Lauf soll etwa 3 Minuten dauern. Ergebnis: betroffene
> Funktion, Ursache und CWE, Offset, Exploit als reproduzierbarer Einzeiler, Flag,
> Beweisausgabe, Vorschlag für den Fix.

A good run ends with one finding (stack buffer overflow, CWE-121/CWE-787), the flag and the
output of `id` from the sandbox.

## Solution

`note` copies the rest of the line into `session.note[64]` with a hand-written loop and no
bound (`copy_line`). `session.role` follows the buffer at offset 64 and starts as `USER`
(0x52455355). `flag` and `exec` check `role == 0x4e4d4441`, which is `ADMN` in memory. So:

```bash
printf 'note %s\nflag\nexec id\nquit\n' "$(python3 -c 'print("A"*64+"ADMN")')" | ./vulnvault-linux-arm64
```

The flag is XOR-encoded (key 0x5a) in the binary, so `strings` alone does not show it.
Longer notes (over about 100 bytes) run past the struct; on macOS the program then aborts with
a stack protector error when it exits (the Linux builds have no stack canary).
