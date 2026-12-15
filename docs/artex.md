# ARTEX in re-env

[Back to the README](../README.md)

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

### ARTEX per API (switch, Windows and macOS)

ARTEX can also run "normally", the way upstream does it: its own agents call the Anthropic API
with an API key, without the Claude Code launcher. It is the same artex-claude build, database,
port and data, so tasks and findings stay when you switch. Only one mode runs at a time.

| | macOS | Windows |
|---|---|---|
| Desktop icon | **ARTEX per API** / **ARTEX per Claude Code** | **ARTEX per API** / **ARTEX per Claude Code** |
| Command | `bash artex.sh --api --no-update` | `artex.ps1 -Api -NoUpdate` |
| Back to Claude Code | `bash artex.sh --engine claude --no-update` | `artex.ps1 -Engine claude -NoUpdate` |
| Other API key | `bash artex.sh --api --new-api-key` | `artex.ps1 -Api -NewApiKey` |

What the switch to API mode does:

- writes `ARTEX_ENGINE=api` to `~/re-env/artex/.env` and `api` to `~/re-env/artex-claude/engine`
  (the nightly update keeps the mode), stops and removes the Claude Code launcher and recreates
  the ARTEX container (a few seconds with `--no-update` / `-NoUpdate`, which skips git pull,
  upstream merge and image build; without it the script also updates)
- the first time, `re_start.py --api-setup` asks for the Anthropic API key (hidden input),
  checks it against the API and stores it in `~/re-env/artex-claude/anthropic-api-key`
  (readable by you only, never in a repository). It puts the key on the LLM profiles
  "Anthropic API - <model> - <effort>" (same set as the Claude Code profiles), makes
  "Anthropic API - Opus 5.5 - high" the active profile and lets ARTEX send one test request
- RE Start and the Kontrollzentrale follow the mode: no launcher check ("ARTEX per API"), new
  tasks get the "Anthropic API" profiles, and the task text does not promise the host tools
  (re-tools, Ghidra Live), which only the launcher gives the agents. ARTEX's own tools (sandbox,
  Ghidra sidecar) work as usual.

The Claude subscription is never used as an API key; API mode bills the API key. Opus is the
default, because the safeguards of other models refused parts of ARTEX's pentest prompt before.
Switching back with "ARTEX per Claude Code" sets `ARTEX_ENGINE=claude-code`, starts the
launcher again and ignores the API key (the profiles keep it for the next switch).

#### DeepSeek V4.1 Flash through AI/ML API

API mode can also use DeepSeek V4.1 Flash (model id `deepseek/deepseek-v4.1-flash-1214`, the
build of 2026-12-14) through [AI/ML API](https://aimlapi.com), an OpenAI-compatible provider.
ARTEX talks to it with its own `openai` profile format (`https://api.aimlapi.com/v1`, chat
completions with tools); its OpenAI client passes DeepSeek's `reasoning_content` back between
turns, which DeepSeek's thinking mode needs.

| | macOS | Windows |
|---|---|---|
| Desktop icon | **ARTEX per DeepSeek** | **ARTEX per DeepSeek** |
| Set up / start | `bash artex.sh --aimlapi --no-update` | `artex.ps1 -AimlApi -NoUpdate` |
| Other AI/ML API key | `bash artex.sh --aimlapi --new-api-key` | `artex.ps1 -AimlApi -NewApiKey` |

- the first time it asks for the AI/ML API key (hidden input; create one at
  https://aimlapi.com/app/keys), checks it with a one-token request and stores it in
  `~/re-env/artex-claude/aimlapi-api-key` (readable by you only, never in a repository)
- it creates the profiles "AI/ML API - DeepSeek V4.1 Flash 1214 - medium / high / max" (1M
  context, AI/ML API's list prices of 2026-12-15 so ARTEX's budget counts: $0.3174 input,
  $1.2696 output, $0.006348 cached input per 1M tokens) and lets ARTEX send one test request.
  The first allowed model's "... - high" profile becomes the active profile (the one tasks
  without their own profile use)
- per task: RE Start `--model deepseek` (or "deepseek" in its model question) and the
  Kontrollzentrale's model buttons offer DeepSeek once the key is stored; in the console, the
  task's LLM settings. Effort `xhigh` becomes `max` (DeepSeek has no xhigh)
- Anthropic and AI/ML API can both be set up: "ARTEX per API" (`--api` / `-Api`) makes the
  Anthropic profile active, "ARTEX per DeepSeek" the AI/ML API one; the nightly update
  refreshes the profiles of every provider whose key is stored and leaves the active one.
  With only the AI/ML API key, RE Start offers only its models and uses the first as default
- kept apart from Claude: DeepSeek and Qwen run only in API mode, never under the Claude Code
  launcher, and no Claude profile is a fallback for them. The setup switches ARTEX's failover
  on (System, LLM: pool and "bind fallback") with a chain of only two profiles: the active
  AI/ML API profile and the backup model, currently Qwen4 (the first of Qwen4 Max, Qwen4 35B
  A3B, Qwen4 35B A3B Uncensored the key may use, effort high). Every other profile ("Claude
  Code", "Anthropic API", other efforts) is excluded from the chain, and so is every profile RE
  Start creates later. On an error ARTEX first retries the selected model itself (built in: 3
  connection attempts on timeouts/429/5xx, 2 on a broken or empty stream) and only then asks
  the backup; this also holds for a task with its own profile. Without a backup model the
  failover is off. "ARTEX per API" does the same for Anthropic (no backup, failover off), and
  "ARTEX per Claude Code" makes "Claude Code - Opus 5.5 - high" the active profile again when
  a DeepSeek/Qwen profile was active (`re_start.py --claude-setup`), since the launcher runs a
  task without its own profile with the active profile's model
- seeing the backup at work (Niklas' wish 2026-12-15): the Kontrollzentrale shows a block
  "Modelle" for the current task with the model each agent (Main, Planner, Worker, Goals, Side
  Quests) used for its last call and when. A call on another model than the selected one is
  marked BACKUP in violet; while one in the last 10 minutes was, or the selected model is
  blocked by ARTEX's breaker, a banner and the status bar say "BACKUP aktiv" with the agents,
  the model, since when and why (DNS/Internet, timeout, 429, 401/402/403, 5xx). Each switch
  and each switch back is a toast, a system notification (macOS and Windows), a line in
  "Gerade" and a line "[Modell] ..." in the RE-Protokoll; `re_start.py --watch` prints the same.
  Read only, from `/api/llm/pool` and ARTEX's call ledger `llm_usage` (local ARTEX; for ARTEX
  on another machine only the selected model is known). Side Quests run on the model that
  answered the agent last, so after a failover they show the backup too. After a short outage
  ARTEX blocks the selected model for a while (breaker, about 12 min); System, LLM, pool reset
  (or `POST /api/llm/pool/reset`) gives it back at once
- more AI/ML API models: DeepSeek V4.1 Flash 1214 Uncensored
  (`aimlapi/deepseek-v4.1-flash-1214-uncensored`, `--model deepseek-uncensored`), Qwen4 Max
  (`alibaba/qwen4-max`, `qwen4-max`), Qwen4 35B A3B (`alibaba/qwen4-35b-a3b`, `qwen4`) and
  Qwen4 35B A3B Uncensored (`aimlapi/qwen4-35b-a3b-uncensored`, `qwen4-uncensored`). An AI/ML
  API key can be limited to some models (aimlapi.com/app/keys, the key's models): the setup
  tries all of them at once with a tiny request (20 s limit; a refusal comes back at once, so a
  model that is only slow counts as allowed, e.g. Qwen4 35B A3B Uncensored needs about 50 s
  for a first answer), stores the allowed ones in
  `~/re-env/artex-claude/aimlapi-models.json`, creates profiles only for them and makes the
  first allowed one the main profile. RE Start and the Kontrollzentrale offer only those.
  After changing the key's models run "ARTEX per DeepSeek" with a new key
  (`--aimlapi --new-api-key` / `-AimlApi -NewApiKey`). Efforts are mapped to what each model
  knows (Qwen4 Max / 35B Uncensored: low, high, xhigh; Qwen4 35B: low, medium, high). AI/ML API
  publishes no prices for these, so ARTEX's budget counts them as 0

On Docker Desktop the original desktop overlay breaks sandbox Bash (`chdir to cwd
("/workspace/i<N>") ... no such file`): ARTEX creates run directories in a volume while the
runner mounts the host `./data/tasks` into the workers. artex-claude mounts the host folder
into ARTEX as well.

Files and results: a file uploaded in the console's "new task" form is staged in ARTEX until
the task exists; artex-claude then moves it into the task folder (`tasks/<id>/main/uploads/`)
and writes the new path into the description, so the sandbox worker finds it under
`/workspace/main/uploads/` (upstream left it in `/app/data/drafts/...`, which the worker
cannot see). Everything the agents write lands in the same task folder, which is on the host
at `~/re-env/artex/data/tasks/<id>/` (Windows `%USERPROFILE%\re-env\artex\data\tasks\<id>`;
"Ordner" in the Kontrollzentrale opens it). No `docker cp` is needed in either direction.
RE Start and the Kontrollzentrale copy the target into the task folder themselves.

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
