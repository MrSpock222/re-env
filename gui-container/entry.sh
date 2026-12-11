#!/bin/bash
# re-env tool container: virtual screen (TigerVNC), window manager (openbox, every tool
# window fills the screen), noVNC web page on :6080 for the Kontrollzentrale, and Ghidra
# Live (pyghidra-mcp --gui, MCP on :8765), restarted when someone closes it.
set -u
W="${GUI_WIDTH:-1600}"; H="${GUI_HEIGHT:-1000}"
LOG=/tmp/re-gui
mkdir -p "$LOG" "$HOME"
export DISPLAY=:1

# a restart of the container (Docker Desktop quit, reboot) keeps /tmp, so the X lock of the
# last run would make Xvnc refuse to start ("Server is already active for display 1") and the
# container loop-restart; nothing else runs here yet, so the lock is always stale
rm -f /tmp/.X1-lock /tmp/.X11-unix/X1

# the screen; the app's noVNC page resizes it to the monitor (SetDesktopSize)
Xvnc :1 -geometry "${W}x${H}" -depth 24 -SecurityTypes None -localhost yes -rfbport 5901 \
  -AcceptSetDesktopSize -AlwaysShared -desktop "re-env Tools" >"$LOG/xvnc.log" 2>&1 &
XVNC=$!
for _ in $(seq 100); do xdpyinfo >/dev/null 2>&1 && break; sleep 0.1; done
xsetroot -solid '#1b1f24' 2>/dev/null || true

openbox --config-file /opt/re-gui/openbox-rc.xml >"$LOG/openbox.log" 2>&1 &
websockify --web /usr/share/novnc 0.0.0.0:6080 localhost:5901 >"$LOG/websockify.log" 2>&1 &

# Ghidra Live: the agents (MCP "ghidra-live") and you work in this one Ghidra
mkdir -p "$GHIDRA_LIVE"
(
  while kill -0 "$XVNC" 2>/dev/null; do
    /opt/venv/bin/pyghidra-mcp --gui -t streamable-http -o 0.0.0.0 -p 8765 \
      --project-path "$GHIDRA_LIVE" --project-name Live >>"$LOG/ghidra.log" 2>&1
    echo "[re-gui] Ghidra Live beendet, starte neu" >>"$LOG/ghidra.log"
    sleep 3
  done
) &

echo "[re-gui] bereit: noVNC :6080, Ghidra Live MCP :8765"
wait "$XVNC"
echo "[re-gui] Bildschirm beendet"
exit 1
