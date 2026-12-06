**🤖 Kan Agent** hands cards from a self-hosted [Kan.bn](https://kan.bn) board to command-line AI agents. You assign a card to an agent, it does the task in a disposable Docker container, and the result comes back to the card as a comment with attachments.

It currently runs **Codex**, and you can add other agent CLIs. Each agent is its own instance of the same executor, with its own Kan user, API key, login, lock, daily limit, and Docker image.

Kan Agent is an independent project. It isn't affiliated with Kan.bn.

![Python](https://img.shields.io/badge/python-3670A0?style=for-the-badge&logo=python&logoColor=ffdd54)
![uv](https://img.shields.io/badge/uv-DE5FE9?style=for-the-badge&logo=uv&logoColor=white)
![Docker](https://img.shields.io/badge/docker-%230db7ed.svg?style=for-the-badge&logo=docker&logoColor=white)

## ⚙️ How it works

A systemd timer starts the executor (`kan_agent.py`) two minutes after its previous run ends. Each run handles at most one card:

```
input list ──► processing list ──► output list
     ▲            (optional)            │
     └────── you send the card back ────┘
```

1. You create a card in the input list and assign it to the agent's Kan user.
2. The executor picks it up and moves it to the processing list, if the board has one.
3. The agent reads the card's title, description, checklists, and comments, then does the task. It also gets the titles of the board's cards as context.
4. The executor posts the agent's summary as a comment, uploads its files, and moves the card to the output list.
5. To ask for changes, comment on the card and move it back to the input list. The agent redoes the task with your feedback.

List names are up to you, and case and spaces don't matter when matching them. The output list gets every finished card, after success or error, so no card runs twice. The executor ignores templates and archived boards.

The container never gets the Kan API key, doesn't run as root, and is deleted at the end. Only the agent's login stays on the host. That's why the agents can run with their approval prompts off.

## 🛠️ Installation

You'll need:

- A Linux machine with systemd, Docker, and `git` that can reach your Kan instance.
- A non-root user in the `docker` group, with [uv](https://docs.astral.sh/uv/getting-started/installation/) installed. The commands below call it `<user>`.
- A Kan user for the agent, with an API key (Settings → API).
- A ChatGPT subscription for Codex.

### 1. Get the code

```bash
sudo git clone https://github.com/davidsantana06/kan-agent.git /opt/kan-agent
sudo chown -R <user>: /opt/kan-agent
cd /opt/kan-agent
uv sync
```

### 2. Build the images

```bash
docker build -t kan-agent-base agents/base
docker build -t kan-agent-codex agents/codex
```

### 3. Create the login and state folders

```bash
sudo mkdir -p /var/lib/kan-agent/codex/auth /var/lib/kan-agent/codex/state
sudo chown -R <user>: /var/lib/kan-agent
```

### 4. Configure the instance

```bash
sudo mkdir -p /etc/kan-agent
sudo cp .env.example /etc/kan-agent/codex.env
sudo chmod 600 /etc/kan-agent/codex.env
sudoedit /etc/kan-agent/codex.env
```

Most values explain themselves. Keep in mind:

- `KAN_API_URL` ends in `/api/v1`.
- `AGENT_NAME` matches the systemd instance name (`codex` in `kan-agent@codex`).
- `KAN_PROCESSING_LIST` and `AGENT_CUSTOM_FILE` must exist, but can be empty.
- `AGENT_CUSTOM_FILE` is relative to the repository, unless it's an absolute path.
- `MAX_FILE_SIZE_MB` can't go above 50, Kan's limit.
- Values with spaces go in quotes, as in `.env.example`.

### 5. Add a customization

The customization goes into the prompt right after `AGENTS.md`. Use it for things like writing style or image format. Its rules override `AGENTS.md`, except for the Output section.

```bash
cp custom.example.md custom.md
```

Git ignores `custom.md`. If the file is missing, the executor stops before it moves the card. For a different customization per agent, use an absolute path, such as `/etc/kan-agent/codex.md`. For none, leave `AGENT_CUSTOM_FILE` empty.

### 6. Log in

Do this once, and follow the instructions on screen. It needs a terminal (`-it`).

```bash
docker run -it --rm --user "$(id -u):$(id -g)" -v /var/lib/kan-agent/codex/auth:/auth kan-agent-codex codex login --device-auth
```

### 7. Join a workspace

The agent only sees the workspaces where it's a member. As a workspace admin, create an invite link in Kan. Then accept it with the agent's API key:

```bash
sudo systemd-run --pipe --wait --collect --quiet -p User=<user> -p EnvironmentFile=/etc/kan-agent/codex.env /home/<user>/.local/bin/uv run --project /opt/kan-agent /opt/kan-agent/kan_join.py <invite-link>
```

The command uses `sudo` because only root can read the `.env` file. Repeat it for each workspace. If uv lives elsewhere, use the path from `command -v uv`.

In each workspace, the agent's user needs these permissions: `board:view`, `list:view`, `card:edit`, and `comment:create`. The `member` role may not have all of them. In Kan, grant the missing ones to the agent's user, or give it a role that has them.

### 8. Schedule it

Create `/etc/systemd/system/kan-agent@.service`:

```ini
[Unit]
Description=Kan Agent (%i)
After=docker.service network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=<user>
EnvironmentFile=/etc/kan-agent/%i.env
ExecStart=/usr/bin/flock -n /run/lock/kan-agent-%i.lock /home/<user>/.local/bin/uv run --project /opt/kan-agent /opt/kan-agent/kan_agent.py
```

Replace `<user>` with your user in `User=` and in `ExecStart`. If uv lives elsewhere, use the path from `command -v uv` in `ExecStart`.

Create `/etc/systemd/system/kan-agent@.timer`:

```ini
[Unit]
Description=Kan Agent (%i) timer

[Timer]
OnBootSec=2min
OnUnitInactiveSec=2min

[Install]
WantedBy=timers.target
```

Then enable the timer:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kan-agent@codex.timer
```

## 🧰 Usage

| Task                  | Command                                                |
| --------------------- | ------------------------------------------------------ |
| Follow the log        | `journalctl -u kan-agent@codex -f`                     |
| Run now               | `sudo systemctl start kan-agent@codex.service`         |
| See today's run count | `cat /var/lib/kan-agent/codex/state/$(date +%F).count` |
| Pause the agent       | `sudo systemctl disable --now kan-agent@codex.timer`   |
| Join a workspace      | Repeat installation step 7.                            |

A run that finds no card writes nothing to the log. Without `sudo`, `journalctl` may show only the executor's output. With `sudo`, it also shows when each run starts and ends.

### Choosing the model

Only the agent's login stays between runs, so set the model in `AGENT_CMD`. Without it, the agent uses its default, which can change when you rebuild the image. A higher reasoning level may need a larger `TASK_TIMEOUT_MINUTES`.

With Codex, `/model` lists the models of your account:

```bash
docker run -it --rm --user "$(id -u):$(id -g)" -v /var/lib/kan-agent/codex/auth:/auth kan-agent-codex codex
```

In `AGENT_CMD`, pass the model ID with `-m` and the reasoning level with `-c model_reasoning_effort`, as in `.env.example`. The ID can differ from the name that `/model` shows.

### Updating

Pull the code and rebuild the images. Rebuilding is also how Codex gets updated.

```bash
cd /opt/kan-agent
git pull
uv sync
docker build --pull --no-cache -t kan-agent-base agents/base
docker build --no-cache -t kan-agent-codex agents/codex
```

### Adding an agent

Create `agents/<agent>/Dockerfile` following the pattern of `agents/codex/Dockerfile`, with a CLI that runs without a terminal or approval prompts. Then repeat installation steps 2 to 8 with the new name, its own `AGENT_CMD`, and its login command. The executor doesn't change.

## 🧹 Uninstalling

```bash
sudo systemctl disable --now kan-agent@codex.timer
sudo rm /etc/systemd/system/kan-agent@.service /etc/systemd/system/kan-agent@.timer
sudo systemctl daemon-reload
docker rmi kan-agent-codex kan-agent-base
sudo rm -rf /opt/kan-agent /etc/kan-agent /var/lib/kan-agent
```

This also deletes Codex's login. To revoke the agent's access to Kan, delete its API key there.

## 🩺 Troubleshooting

| Symptom                                  | Likely cause                                                                                  | Fix                                                     |
| ---------------------------------------- | --------------------------------------------------------------------------------------------- | ------------------------------------------------------- |
| The card stays in the input list.        | It isn't assigned to the agent's user, the board was skipped, or the daily limit was reached. | Look for "skipped" or "Daily limit reached" in the log. |
| "Board … skipped" about its lists.       | The board has the input list but no output list, or two of its lists have the same name.      | Rename the lists.                                       |
| "… skipped: Kan returned 403" or "404".  | The agent's user lacks a permission (403), or Kan can't find the board (404).                 | For 403, grant the permissions from step 7.             |
| Comment "the agent exited with code N".  | The agent failed, often due to an expired login.                                              | Check the log. If the login expired, repeat step 6.     |
| Comment "exceeded the time limit".       | The task took longer than `TASK_TIMEOUT_MINUTES`.                                             | Raise the limit or split the task.                      |
| Error 404 or 405 when moving a card.     | Kan changed: the executor uses `PUT /cards/{id}`, newer versions use `PATCH`.                 | Update `_move_card` in `kan_agent.py`.                  |
| `status=217/USER` in `systemctl status`. | `User=` in the service is still `<user>`, or that user doesn't exist.                         | Fix `User=`, then run `sudo systemctl daemon-reload`.   |
