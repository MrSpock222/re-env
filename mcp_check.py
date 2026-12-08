"""Checks that an MCP stdio server starts and answers "initialize".

Usage: python mcp_check.py <timeout-seconds> -- <server command> [args...]
Exit code 0 when the server answered, 1 otherwise (the reason goes to stdout).
The installers run it after a package upgrade, before they keep the new packages.
"""
import json
import subprocess
import sys
import threading

timeout = float(sys.argv[1])
cmd = sys.argv[sys.argv.index("--") + 1:]
req = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
       "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                  "clientInfo": {"name": "re-env-check", "version": "1"}}}

p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
err = []
err_reader = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
err_reader.start()
p.stdin.write((json.dumps(req) + "\n").encode())
p.stdin.flush()

answer = []


def read():
    # Skip notifications and log lines until the answer to id 1 arrives.
    for line in p.stdout:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if msg.get("id") == 1:
            answer.append(msg)
            return


t = threading.Thread(target=read, daemon=True)
t.start()
t.join(timeout)
# Closing stdin ends a stdio server cleanly. On Windows a venv python.exe is a launcher
# with the real interpreter as its child, which kill() would leave running.
p.stdin.close()
try:
    p.wait(10)
except subprocess.TimeoutExpired:
    p.kill()
    p.wait()
err_reader.join(2)

if answer and "result" in answer[0]:
    print("ok")
    sys.exit(0)
if answer:
    print("error answer: " + json.dumps(answer[0])[:300])
else:
    tail = (err[0] if err else b"").decode("utf-8", "replace").strip().splitlines()[-3:]
    print("no answer in %gs; stderr: %s" % (timeout, " | ".join(tail)))
sys.exit(1)
