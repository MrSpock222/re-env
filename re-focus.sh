#!/bin/bash
# Bring the window Claude is working in to the front (macOS), so the user can watch live.
#
#   re-focus.sh [--auto|--start] TARGET [FILE]
#     ghidra   Ghidra Live (the pyghidra-mcp --gui process)
#     log      the "Claude RE-Protokoll" Terminal window (live log of re-tools calls)
#     die      Detect It Easy app (opens FILE in it when given)
#     imhex    ImHex app (opens FILE in it when given)
#
#   --auto   called from a Claude Code hook: never starts anything, and does nothing
#            while ~/re-env/focus-off exists (touch it to turn the automatic focus off)
#   --start  starts the target when it is not running (Ghidra Live and the log window
#            through their desktop launchers)
#
# Raising Ghidra goes through System Events: macOS asks once whether the terminal
# that runs Claude Code may control "System Events" (allow it). Always exits 0.

ROOT="${RE_ENV_HOME:-$HOME/re-env}"
MODE=""
case "$1" in --auto|--start) MODE="$1"; shift ;; esac
TARGET="$1"; FILE="${2:-}"

[ "$(uname)" = Darwin ] || { echo "focus: macOS only"; exit 0; }
# While the Kontrollzentrale app runs it touches $ROOT/kz-embed and shows the tool windows
# itself (live capture): then tools still open and follow Claude, but stay behind the app
# (open -g, no raising). RE_ENV_FORCE_FRONT=1 (the app's "open window" button) raises anyway.
EMBED=0
if [ -e "$ROOT/kz-embed" ] && [ "${RE_ENV_FORCE_FRONT:-}" != 1 ] \
   && [ $(( $(date +%s) - $(stat -f %m "$ROOT/kz-embed" 2>/dev/null || echo 0) )) -lt 90 ]; then
  EMBED=1
fi
focus_event() {  # tool -> one line for the Kontrollzentrale's live view
  mkdir -p "$ROOT/logs"
  printf '{"t": %s, "tool": "%s"}\n' "$(date +%s)" "$1" >> "$ROOT/logs/focus.jsonl"
}
if [ "$MODE" = --auto ]; then
  [ -e "$ROOT/focus-off" ] && exit 0
  # The hook passes the tool call as JSON on stdin. show_window raises its own target.
  case "$(cat)" in *show_window*) exit 0 ;; esac
fi

front_pid() {  # pid -> make that process frontmost
  osascript -e "tell application \"System Events\" to set frontmost of (first process whose unix id is $1) to true" >/dev/null 2>&1
}

app_path() {  # name of the .app -> first install found
  local a
  for a in "$ROOT/apps/$1.app" "/Applications/$1.app" "$HOME/Applications/$1.app"; do
    [ -d "$a" ] && { echo "$a"; return 0; }
  done
  return 1
}

open_app() {  # app-name binary-name
  local app; app="$(app_path "$1")" || { echo "$1 is not installed"; return; }
  if [ "$MODE" = --auto ] && ! pgrep -f "$app/Contents/MacOS/" >/dev/null; then return; fi
  local bg=""; [ "$EMBED" = 1 ] && bg="-g"
  if [ -n "$FILE" ]; then open $bg -a "$app" "$FILE" 2>/dev/null; else open $bg -a "$app" 2>/dev/null; fi && {
    echo "$1 in front${FILE:+ with $FILE}"; return; }
  # LaunchServices refused the bundle: start the binary directly and raise it by pid.
  local pid; pid="$(pgrep -f "$app/Contents/MacOS/$2" | head -1)"
  if [ -z "$pid" ]; then
    nohup "$app/Contents/MacOS/$2" ${FILE:+"$FILE"} >/dev/null 2>&1 &
    pid=$!; sleep 1
  fi
  [ "$EMBED" = 1 ] && { echo "$1 started, shown in the Kontrollzentrale"; return; }
  front_pid "$pid"; echo "$1 in front (started directly)"
}

case "$TARGET" in
  ghidra)
    pid="$(pgrep -f 'pyghidra-mcp.*--gui' | head -1)"
    if [ -z "$pid" ]; then
      # Ghidra Live in the tool container (re_gui.py): show it there, never start the host
      # launcher next to it (it would stop at its "already running" note).
      if [ "$MODE" = --start ] && [ -f "$ROOT/re_gui.py" ] && [ -x "$ROOT/venv/bin/python" ] \
         && { "$ROOT/venv/bin/python" "$ROOT/re_gui.py" host-check >/dev/null 2>&1; [ $? = 3 ]; }; then
        focus_event ghidra
        "$ROOT/venv/bin/python" "$ROOT/re_gui.py" show ghidra >/dev/null 2>&1
        echo "Ghidra Live runs already (tool container: Kontrollzentrale or http://127.0.0.1:6080/kz.html, or another window)"
        exit 0
      fi
      if [ "$MODE" = --start ] && [ -f "$HOME/Desktop/Ghidra Live (Claude).command" ]; then
        open "$HOME/Desktop/Ghidra Live (Claude).command"
        echo "Ghidra Live is starting (about 30 s); the window comes up in front"
      else
        echo "Ghidra Live is not running (desktop launcher 'Ghidra Live (Claude)')"
      fi
      exit 0
    fi
    focus_event ghidra
    [ "$EMBED" = 1 ] && { echo "Ghidra Live is shown in the Kontrollzentrale"; exit 0; }
    # The Ghidra window belongs to the pyghidra-mcp process (JVM in-process) or a child.
    for p in "$pid" $(pgrep -P "$pid"); do front_pid "$p" && { echo "Ghidra Live in front"; exit 0; }; done
    echo "could not raise Ghidra (allow the terminal to control System Events in System Settings > Privacy & Security > Automation)"
    ;;
  log)
    [ "$EMBED" = 1 ] && { echo "the RE log is shown in the Kontrollzentrale"; exit 0; }
    # The launcher writes its tty to $ROOT/.log-tty and sets the window title.
    TTY="$(cat "$ROOT/.log-tty" 2>/dev/null)"
    r="$(osascript - "$TTY" <<'EOF' 2>/dev/null
on run argv
  set wantTty to item 1 of argv
  tell application "Terminal"
    repeat with w in windows
      repeat with t in tabs of w
        if (wantTty is not "" and tty of t is wantTty and (processes of t) contains "tail") or (name of w contains "Claude RE-Protokoll") then
          set selected of t to true
          set index of w to 1
          activate
          return "ok"
        end if
      end repeat
    end repeat
  end tell
  return "none"
end run
EOF
)"
    if [ "$r" = ok ]; then echo "RE log window in front"
    elif [ "$MODE" = --start ] && [ -f "$HOME/Desktop/Claude RE-Protokoll.command" ]; then
      open "$HOME/Desktop/Claude RE-Protokoll.command"; echo "RE log window opened"
    else echo "RE log window is not open (desktop launcher 'Claude RE-Protokoll')"; fi
    ;;
  die)   open_app die die ;;
  imhex) open_app ImHex imhex ;;
  *) echo "unknown target '$TARGET' (ghidra, log, die, imhex)" ;;
esac
exit 0
