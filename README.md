# kan-agent

Connects command-line AI agents to a self-hosted [Kan.bn](https://kan.bn) instance. In this version, the agents are Codex and the Antigravity CLI (`agy`).

## Overview

The executor (`kan_agent.py`) polls Kan and looks for a card assigned to the agent's user. It runs the agent in a disposable container and returns the result to the card.

Each agent is one instance of the executor. All instances use the same code. The environment file of the instance sets the configuration. Each instance has its own Kan user, API key, login, lock, daily limit, and Docker image.

Each run processes at most one card and then stops. The systemd timer starts the executor 2 minutes after the previous run ends.

## Flow

```
input list ──► processing list ──► output list
     ▲            (optional)            │
     └──── the human returns the card ──┘
```

1. A human creates the card in the input list and assigns it to the agent's user.
2. The executor finds the card. If the board has the processing list, the executor moves the card to it.
3. The agent reads the title, the description, and the comments of the card. Then it does the task.
4. The executor posts the summary as a comment and uploads the attachments.
5. The executor moves the card to the output list.
6. The human reviews the result. To ask for changes, the human adds a comment and moves the card back to the input list. The agent does the task again and reads the new comments.

### Lists

Each variable name tells the role of the list in the flow. The list name in Kan is free.

| Variable | Role | Required |
|---|---|---|
| `KAN_INPUT_LIST` | Receives new tasks and returned cards. | Yes |
| `KAN_PROCESSING_LIST` | Receives the card during the run. If the value is empty, the card stays in the input list. | No |
| `KAN_OUTPUT_LIST` | Receives the card at the end, after a success or an error. It prevents a second run on the same card. | Yes |

The search ignores letter case and all whitespace. For example, "To do · Agents" matches "todo·AGENTS".

The executor skips a board and writes a warning to the log in these cases:

- The board has the input list, but it does not have the output list.
- Two lists on the board have matching names.

### Agent contract

The executor creates a temporary folder for each task and mounts it in the container:

| Path in the container | Content |
|---|---|
| `/task/prompt.md` | `AGENTS.md`, then the customization (if set), then the card. Read-only. |
| `/output/summary.md` | The summary of the task. Required. |
| `/output/files/` | The attachments. Optional. |
| `/auth` | The agent's login, in a host folder. |

The executor changes each attachment name to kebab-case. It skips files larger than `MAX_FILE_SIZE_MB` and writes a warning to the log.

The task fails in three cases: the time limit ends, the agent exits with a code other than 0, or the agent does not write `summary.md`. In each case, the executor posts an error comment and moves the card to the output list.

### Security

- Only the executor knows the Kan key. The container gets only the `/task`, `/output`, and `/auth` folders.
- The container runs with the UID of the user that starts the executor. It does not run as root.
- The agents run with their approval prompts turned off, because the disposable container is the sandbox.
- The container runs with `docker run --rm`. Docker deletes everything at the end, including the installed skills. Only the login file stays on the host.

## Structure

| Path | Purpose |
|---|---|
| `kan_agent.py` | The executor. |
| `AGENTS.md` | The agent's instructions. The executor replaces the placeholders `{AGENT_LANGUAGE}`, `{MAX_FILE_SIZE_MB}`, and `{TASK_TIMEOUT_MINUTES}`. |
| `custom.example.md` | An example customization. |
| `.env.example` | An example environment file for one instance. |
| `pyproject.toml`, `uv.lock` | The Python dependencies, managed with [uv](https://docs.astral.sh/uv/). |
| `agents/base/Dockerfile` | The `kan-agent-base` image: Node.js, the `skills` CLI, `git`, `python3`, `curl`, and `zip`. |
| `agents/codex/Dockerfile` | The `kan-agent-codex` image. |
| `agents/agy/Dockerfile` | The `kan-agent-agy` image. |

The executor uses two dependencies:

- `requests`: makes the HTTP calls shorter and easier to read.
- `python-slugify`: converts attachment names to kebab-case, including names with accents.

## Requirements

- A VPS with Docker, `git`, and access to Kan through Tailscale.
- The user `davidsantana06` in the `docker` group.
- [uv](https://docs.astral.sh/uv/getting-started/installation/) installed for the user `davidsantana06`.
- One Kan user for each agent, with an API key (Settings → API).
- One subscription account for each agent: ChatGPT for Codex and Google for agy.

## Installation

The commands below use Codex as the example. For agy, replace `codex` with `agy`.

### 1. Code

```bash
sudo git clone <repository-url> /opt/kan-agent
sudo chown -R davidsantana06: /opt/kan-agent
cd /opt/kan-agent
uv sync
```

### 2. Images

Build the base image first. The agent images use it.

```bash
docker build -t kan-agent-base agents/base
docker build -t kan-agent-codex agents/codex
docker build -t kan-agent-agy agents/agy
```

### 3. Login and state folders

```bash
sudo mkdir -p /var/lib/kan-agent/codex/auth /var/lib/kan-agent/codex/state
sudo chown -R davidsantana06: /var/lib/kan-agent
```

### 4. Environment file

```bash
sudo mkdir -p /etc/kan-agent
sudo cp .env.example /etc/kan-agent/codex.env
sudo chmod 600 /etc/kan-agent/codex.env
sudoedit /etc/kan-agent/codex.env
```

systemd reads this file as root, so the file can have mode `600`. Put each value that contains spaces in double quotes. Put `AGENT_CMD` in single quotes, so that the `$(...)` in the agy command does not run when the file loads.

| Variable | Description |
|---|---|
| `KAN_API_URL` | The address of the Kan API, with `/api/v1` at the end. |
| `KAN_API_KEY` | The API key of the agent's Kan user. |
| `KAN_INPUT_LIST` | The name of the input list. |
| `KAN_PROCESSING_LIST` | The name of the processing list. The variable must exist, but it can be empty. |
| `KAN_OUTPUT_LIST` | The name of the output list. |
| `AGENT_NAME` | The name of the instance. It shows in the error comment. Use the systemd instance name. |
| `AGENT_IMAGE` | The Docker image of the agent. |
| `AGENT_CMD` | The command that runs the agent in the container. |
| `AGENT_AUTH_DIR` | The host folder with the agent's login. |
| `AGENT_CUSTOM_FILE` | The customization file. A relative path starts at the repository folder. The variable must exist, but it can be empty. |
| `AGENT_LANGUAGE` | The language of the summary and of the text files, for example `en`. |
| `MAX_FILE_SIZE_MB` | The maximum size of each attachment. The Kan limit is 50. |
| `TASK_TIMEOUT_MINUTES` | The maximum duration of each task. |
| `DAILY_LIMIT` | The maximum number of runs in one day. |
| `STATE_DIR` | The folder of the daily counter. |

Values that change for each agent:

| Variable | Codex | agy |
|---|---|---|
| `AGENT_NAME` | `codex` | `agy` |
| `AGENT_IMAGE` | `kan-agent-codex` | `kan-agent-agy` |
| `AGENT_CMD` | `'codex exec --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check --ephemeral - < /task/prompt.md'` | `'agy -p "$(cat /task/prompt.md)" --dangerously-skip-permissions'` |
| `AGENT_AUTH_DIR` | `/var/lib/kan-agent/codex/auth` | `/var/lib/kan-agent/agy/auth` |
| `STATE_DIR` | `/var/lib/kan-agent/codex/state` | `/var/lib/kan-agent/agy/state` |

### 5. Customization

The customization file goes into the prompt after `AGENTS.md`. Use it to set, for example, the writing style and the image format. Its rules have priority over `AGENTS.md`, except in the Output section.

```bash
cp custom.example.md custom.md
```

Git ignores `custom.md`. If the file does not exist, the executor stops before it moves the card. To give each agent a different customization, use an absolute path, for example `/etc/kan-agent/codex.md`. To use no customization, leave `AGENT_CUSTOM_FILE` empty.

### 6. Login

Log in one time for each agent. The command needs a terminal (`-it`).

Codex:

```bash
docker run -it --rm --user "$(id -u):$(id -g)" -v /var/lib/kan-agent/codex/auth:/auth kan-agent-codex codex login --device-auth
```

agy:

```bash
docker run -it --rm --user "$(id -u):$(id -g)" -v /var/lib/kan-agent/agy/auth:/auth kan-agent-agy agy -p "Say hi"
```

agy shows a URL. Open the URL in a browser, log in, and paste the code in the terminal within 60 seconds. agy answers the message when the login is complete. Do not use the interactive mode of agy (without `-p`), because its screen breaks the URL.

After the login, the login folder contains `auth.json` for Codex (plus a lock file) and `antigravity-oauth-token` for agy.

### 7. Scheduling

Create `/etc/systemd/system/kan-agent@.service`:

```ini
[Unit]
Description=kan-agent (%i)
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=davidsantana06
EnvironmentFile=/etc/kan-agent/%i.env
ExecStart=/usr/bin/flock -n /run/lock/kan-agent-%i.lock /home/davidsantana06/.local/bin/uv run --project /opt/kan-agent /opt/kan-agent/kan_agent.py
```

Create `/etc/systemd/system/kan-agent@.timer`:

```ini
[Unit]
Description=kan-agent (%i) timer

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target
```

Enable one timer for each agent:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kan-agent@codex.timer kan-agent@agy.timer
```

The instance name (`codex` in `kan-agent@codex`) selects the environment file and the lock. `flock -n` prevents two runs of the same instance at the same time. Different instances run in parallel.

## Operation

| Task | Command |
|---|---|
| Read the log | `journalctl -u kan-agent@codex -f` |
| Run now | `sudo systemctl start kan-agent@codex.service` |
| Read today's counter | `cat /var/lib/kan-agent/codex/state/$(date +%F).count` |
| Pause an agent | `sudo systemctl disable --now kan-agent@codex.timer` |

### Update

```bash
cd /opt/kan-agent
git pull
uv sync
docker build --pull --no-cache -t kan-agent-base agents/base
docker build --no-cache -t kan-agent-codex agents/codex
docker build --no-cache -t kan-agent-agy agents/agy
```

The agent CLIs change version only when you rebuild the images. The automatic update of agy is off.

## Add an agent

1. Create the folder `agents/<agent>/` with a `Dockerfile` that follows the same pattern as the others:
   - Start with `FROM kan-agent-base`.
   - Install the agent CLI as `root`, then set `USER node` again.
   - Create a link from the agent's login file to `/auth`.
   - Set `ENV SKILLS_AGENT=<id>`, with the agent identifier of the `skills` CLI.
2. Make sure that the CLI runs without a terminal, reads the prompt, writes files, and does not ask for approval.
3. Do installation steps 2 to 7 with the name of the new agent.

The executor code does not change.

## Troubleshooting

| Symptom | Probable cause | Fix |
|---|---|---|
| The card stays in the input list. | The card is not assigned to the agent's user, the executor skipped the board, or the instance reached the daily limit. | Read the log. Look for "skipped" or "Daily limit reached". |
| Comment "the agent exited with code N". | The agent failed. A frequent cause is an expired login. | Read the log. If the login expired, do step 6 again. |
| Comment "exceeded the time limit". | The task took longer than `TASK_TIMEOUT_MINUTES`. | Increase the value or split the task. |
| `FileNotFoundError` in the log. | The file in `AGENT_CUSTOM_FILE` does not exist. | Copy `custom.example.md` (step 5) or leave the variable empty. |
| An attachment is missing on the card. | The file is larger than `MAX_FILE_SIZE_MB`. | Read the warning in the log. |
| Error 404 or 405 when the executor moves the card. | The Kan version changed. The executor uses `PUT /cards/{id}`, and newer Kan versions use `PATCH`. | Change `_move` in `kan_agent.py`. |
