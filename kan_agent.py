import logging
import mimetypes
import os
import subprocess
import tempfile
from datetime import date
from pathlib import Path
from urllib.parse import quote

import requests
from slugify import slugify

_ROOT = Path(__file__).parent
_AGENTS_FILE = _ROOT / "AGENTS.md"
_PROMPT_VARIABLES = ("AGENT_LANGUAGE", "MAX_FILE_SIZE_MB", "TASK_TIMEOUT_MINUTES")
_LIST_VARIABLES = ("KAN_INPUT_LIST", "KAN_PROCESSING_LIST", "KAN_OUTPUT_LIST")
_COMMENT_ADDED = "card.updated.comment.added"
_TIMEOUT_EXIT_CODE = 124


def _api(method, path, headers=None, **kwargs):
    response = requests.request(
        method,
        os.environ["KAN_API_URL"] + path,
        headers={"Authorization": f"Bearer {os.environ['KAN_API_KEY']}", **(headers or {})},
        timeout=60,
        **kwargs,
    )
    response.raise_for_status()
    return response.json()


def _comment(card_id, text):
    _api("POST", f"/cards/{card_id}/comments", json={"comment": text})


def _move(card_id, list_id):
    _api("PUT", f"/cards/{card_id}", json={"listPublicId": list_id})


def _normalize(name):
    return "".join(name.split()).casefold()


def _find_lists(board):
    matches = {
        variable: [
            item["publicId"]
            for item in board["lists"]
            if _normalize(item["name"]) == _normalize(os.environ[variable])
        ]
        for variable in _LIST_VARIABLES
    }
    if not matches["KAN_INPUT_LIST"]:
        return None
    if any(len(ids) > 1 for ids in matches.values()):
        logging.warning("Board %r skipped: two lists have the same name.", board["name"])
        return None
    if not matches["KAN_OUTPUT_LIST"]:
        logging.warning("Board %r skipped: it has no output list.", board["name"])
        return None
    return {variable: ids[0] if ids else None for variable, ids in matches.items()}


def _candidates(email):
    for membership in _api("GET", "/workspaces"):
        workspace_id = membership["workspace"]["publicId"]
        for board in _api("GET", f"/workspaces/{workspace_id}/boards"):
            lists = _find_lists(board)
            if not lists:
                continue
            detail = _api("GET", f"/boards/{board['publicId']}")
            cards = next(
                item["cards"]
                for item in detail["lists"]
                if item["publicId"] == lists["KAN_INPUT_LIST"]
            )
            for card in cards:
                if any(member["email"] == email for member in card["members"]):
                    yield card["publicId"], lists


def _comments(card, email):
    comments = []
    for activity in card["activities"]:
        if activity["type"] != _COMMENT_ADDED:
            continue
        user = activity["user"] or activity["member"]["user"]
        mark = " (you)" if user["email"] == email else ""
        comments.append(
            f"### {user['name'] or user['email']}{mark} · {activity['createdAt']}\n\n"
            f"{activity['comment']['comment']}"
        )
    return comments or ["(none)"]


def _prompt(card, email):
    instructions = _AGENTS_FILE.read_text()
    for variable in _PROMPT_VARIABLES:
        instructions = instructions.replace(f"{{{variable}}}", os.environ[variable])
    sections = [instructions]
    if os.environ["AGENT_CUSTOM_FILE"]:
        sections += ["# Customizations", (_ROOT / os.environ["AGENT_CUSTOM_FILE"]).read_text()]
    sections += ["# Card", "## Title", card["title"], "## Description"]
    sections += [card["description"] or "(empty)", "## Comments", *_comments(card, email)]
    return "\n\n".join(sections)


def _run_agent(work, prompt):
    task, output = work / "task", work / "output"
    task.mkdir()
    (output / "files").mkdir(parents=True)
    (task / "prompt.md").write_text(prompt)
    minutes = os.environ["TASK_TIMEOUT_MINUTES"]
    code = subprocess.run(
        [
            "docker", "run", "--rm",
            "--user", f"{os.getuid()}:{os.getgid()}",
            "-v", f"{task}:/task:ro",
            "-v", f"{output}:/output",
            "-v", f"{os.environ['AGENT_AUTH_DIR']}:/auth",
            os.environ["AGENT_IMAGE"],
            "timeout", "-k", "30s", f"{minutes}m", "sh", "-c", os.environ["AGENT_CMD"],
        ]
    ).returncode
    if code == _TIMEOUT_EXIT_CODE:
        raise RuntimeError(f"the agent exceeded the time limit of {minutes} minutes")
    if code:
        raise RuntimeError(f"the agent exited with code {code}")
    summary = output / "summary.md"
    if not summary.exists():
        raise RuntimeError("the agent did not write summary.md")
    return summary.read_text()


def _upload_files(card_id, folder):
    limit = int(os.environ["MAX_FILE_SIZE_MB"]) * 1024 * 1024
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.stat().st_size > limit:
            logging.warning("File %r skipped: not a file or larger than the limit.", path.name)
            continue
        name = slugify(path.stem) + path.suffix.lower()
        _api(
            "POST",
            f"/cards/{card_id}/attachments",
            data=path.read_bytes(),
            headers={
                "Content-Type": "application/octet-stream",
                "x-original-filename": quote(name),
                "x-file-content-type": mimetypes.guess_type(name)[0] or "application/octet-stream",
            },
        )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    counter = Path(os.environ["STATE_DIR"], f"{date.today()}.count")
    runs = int(counter.read_text()) if counter.exists() else 0
    if runs >= int(os.environ["DAILY_LIMIT"]):
        logging.info("Daily limit reached.")
        raise SystemExit
    email = _api("GET", "/users/me")["email"]
    card_id, lists = next(_candidates(email), (None, None))
    if not card_id:
        raise SystemExit
    counter.parent.mkdir(parents=True, exist_ok=True)
    counter.write_text(str(runs + 1))
    card = _api("GET", f"/cards/{card_id}")
    logging.info("Card %s: %s", card_id, card["title"])
    prompt = _prompt(card, email)
    if lists["KAN_PROCESSING_LIST"]:
        _move(card_id, lists["KAN_PROCESSING_LIST"])
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        try:
            summary = _run_agent(Path(work), prompt)
            _comment(card_id, summary)
            _upload_files(card_id, Path(work, "output", "files"))
        except RuntimeError as error:
            logging.error("Card %s failed: %s", card_id, error)
            _comment(card_id, f"{os.environ['AGENT_NAME']} failed: {error}.")
    _move(card_id, lists["KAN_OUTPUT_LIST"])
