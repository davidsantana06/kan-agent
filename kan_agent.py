from datetime import date
from pathlib import Path
from urllib.parse import quote
import logging
import mimetypes
import os
import subprocess
import tempfile

from slugify import slugify
import requests

_ROOT = Path(__file__).parent
_AGENTS_FILE = _ROOT / "AGENTS.md"
_PROMPT_VARIABLES = ("AGENT_LANGUAGE", "MAX_FILE_SIZE_MB", "TASK_TIMEOUT_MINUTES")
_LIST_VARIABLES = ("KAN_INPUT_LIST", "KAN_PROCESSING_LIST", "KAN_OUTPUT_LIST")
_COMMENT_ADDED = "card.updated.comment.added"
_TIMEOUT_EXIT_CODE = 124
_SKIPPED_STATUSES = (403, 404)
_BOARD_FILTERS = {"type": "regular", "archived": "false"}
_LOGGER = logging.getLogger(__name__)

_USER_ENDPOINT = "/users/me"
_WORKSPACES_ENDPOINT = "/workspaces"
_BOARDS_ENDPOINT = "/workspaces/{workspace_id}/boards"
_BOARD_ENDPOINT = "/boards/{board_id}"
_CARD_ENDPOINT = "/cards/{card_id}"
_COMMENTS_ENDPOINT = "/cards/{card_id}/comments"
_ATTACHMENTS_ENDPOINT = "/cards/{card_id}/attachments"


def call_api(method, path, headers=None, **kwargs):
    url = os.environ["KAN_API_URL"] + path
    auth_headers = {"Authorization": f"Bearer {os.environ['KAN_API_KEY']}"}

    response = requests.request(
        method,
        url,
        headers={**auth_headers, **(headers or {})},
        timeout=60,
        **kwargs,
    )
    response.raise_for_status()

    return response.json()


def _add_comment(card_id, text):
    endpoint = _COMMENTS_ENDPOINT.format(card_id=card_id)
    call_api("POST", endpoint, json={"comment": text})


def _move_card(card_id, list_id):
    endpoint = _CARD_ENDPOINT.format(card_id=card_id)
    call_api("PUT", endpoint, json={"listPublicId": list_id})


def _normalize_name(name):
    return "".join(name.split()).casefold()


def _find_lists(board):
    matches = {}
    for variable in _LIST_VARIABLES:
        name = _normalize_name(os.environ[variable])
        matches[variable] = [
            board_list["publicId"]
            for board_list in board["lists"]
            if _normalize_name(board_list["name"]) == name
        ]

    has_input_list = bool(matches["KAN_INPUT_LIST"])
    if not has_input_list:
        return None

    has_duplicate_names = any(len(ids) > 1 for ids in matches.values())
    if has_duplicate_names:
        _LOGGER.warning(
            "Board %r skipped: two lists have the same name.", board["name"]
        )
        return None

    has_output_list = bool(matches["KAN_OUTPUT_LIST"])
    if not has_output_list:
        _LOGGER.warning("Board %r skipped: it has no output list.", board["name"])
        return None

    return {variable: ids[0] if ids else None for variable, ids in matches.items()}


def _get_or_skip(kind, name, endpoint, **kwargs):
    try:
        return call_api("GET", endpoint, **kwargs)
    except requests.HTTPError as error:
        status = error.response.status_code
        if status not in _SKIPPED_STATUSES:
            raise

        _LOGGER.warning("%s %r skipped: Kan returned %s.", kind, name, status)
        return None


def _find_candidates(email):
    for membership in call_api("GET", _WORKSPACES_ENDPOINT):
        workspace = membership["workspace"]
        boards_endpoint = _BOARDS_ENDPOINT.format(workspace_id=workspace["publicId"])
        boards = _get_or_skip(
            "Workspace", workspace["name"], boards_endpoint, params=_BOARD_FILTERS
        )
        if boards is None:
            continue

        for board in boards:
            lists = _find_lists(board)
            if not lists:
                continue

            board_endpoint = _BOARD_ENDPOINT.format(board_id=board["publicId"])
            board_detail = _get_or_skip("Board", board["name"], board_endpoint)
            if board_detail is None:
                continue

            input_list_id = lists["KAN_INPUT_LIST"]
            cards = next(
                board_list["cards"]
                for board_list in board_detail["lists"]
                if board_list["publicId"] == input_list_id
            )

            for card in cards:
                is_member = any(member["email"] == email for member in card["members"])
                if is_member:
                    yield card["publicId"], lists, board_detail


def _format_section(header, lines):
    body = "\n".join(lines) or "(empty)"
    return f"### {header}\n\n{body}"


def _format_comments(card, email):
    comments = []

    for activity in card["activities"]:
        is_comment = activity["type"] == _COMMENT_ADDED
        if not is_comment:
            continue

        user = activity["user"] or activity["member"]["user"]
        is_own = user["email"] == email
        mark = " (you)" if is_own else ""
        author = user["name"] or user["email"]
        header = f"{author}{mark} · {activity['createdAt']}"
        body = activity["comment"]["comment"]
        comments.append(_format_section(header, [body]))

    return comments or ["(none)"]


def _format_checklists(card):
    checklists = []

    for checklist in sorted(card["checklists"], key=lambda item: item["index"]):
        lines = []
        for item in sorted(checklist["items"], key=lambda item: item["index"]):
            mark = "x" if item["completed"] else " "
            lines.append(f"- [{mark}] {item['title']}")

        checklists.append(_format_section(checklist["name"], lines))

    return checklists or ["(none)"]


def _format_board(board, card_id):
    lists = []

    for board_list in board["lists"]:
        lines = []
        for card in board_list["cards"]:
            mark = " (this card)" if card["publicId"] == card_id else ""
            lines.append(f"- {card['title']}{mark}")

        lists.append(_format_section(board_list["name"], lines))

    return lists or ["(none)"]


def _build_prompt(card, board, email):
    instructions = _AGENTS_FILE.read_text()
    for variable in _PROMPT_VARIABLES:
        placeholder = f"{{{variable}}}"
        instructions = instructions.replace(placeholder, os.environ[variable])

    sections = [instructions]

    custom_file = os.environ["AGENT_CUSTOM_FILE"]
    if custom_file:
        sections += ["# Customizations", (_ROOT / custom_file).read_text()]

    sections += [
        "# Card",
        "## Title",
        card["title"],
        "## Description",
        card["description"] or "(empty)",
        "## Checklists",
        *_format_checklists(card),
        "## Comments",
        *_format_comments(card, email),
        "# Board",
        "## Title",
        board["name"],
        "## Lists",
        *_format_board(board, card["publicId"]),
    ]

    return "\n\n".join(sections)


def _run_agent(work, prompt):
    task = work / "task"
    output = work / "output"
    task.mkdir()
    (output / "files").mkdir(parents=True)
    (task / "prompt.md").write_text(prompt)

    minutes = os.environ["TASK_TIMEOUT_MINUTES"]
    command = [
        *["docker", "run", "--rm"],
        *["--user", f"{os.getuid()}:{os.getgid()}"],
        *["-v", f"{task}:/task:ro"],
        *["-v", f"{output}:/output"],
        *["-v", f"{os.environ['AGENT_AUTH_DIR']}:/auth"],
        os.environ["AGENT_IMAGE"],
        *["timeout", "-k", "30s", f"{minutes}m", "sh", "-c", os.environ["AGENT_CMD"]],
    ]
    code = subprocess.run(command, check=False).returncode

    is_timeout = code == _TIMEOUT_EXIT_CODE
    if is_timeout:
        raise RuntimeError(f"the agent exceeded the time limit of {minutes} minutes")

    has_failed = code != 0
    if has_failed:
        raise RuntimeError(f"the agent exited with code {code}")

    summary = output / "summary.md"
    has_summary = summary.exists()
    if not has_summary:
        raise RuntimeError("the agent did not write summary.md")

    return summary.read_text()


def _upload_files(card_id, folder):
    size_limit = int(os.environ["MAX_FILE_SIZE_MB"]) * 1024 * 1024
    endpoint = _ATTACHMENTS_ENDPOINT.format(card_id=card_id)

    for path in sorted(folder.iterdir()):
        is_uploadable = path.is_file() and path.stat().st_size <= size_limit
        if not is_uploadable:
            _LOGGER.warning(
                "File %r skipped: not a file or larger than the limit.", path.name
            )
            continue

        name = slugify(path.stem) + path.suffix.lower()
        content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
        headers = {
            "Content-Type": "application/octet-stream",
            "x-original-filename": quote(name),
            "x-file-content-type": content_type,
        }
        content = path.read_bytes()
        call_api("POST", endpoint, data=content, headers=headers)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    counter = Path(os.environ["STATE_DIR"], f"{date.today()}.count")
    runs = int(counter.read_text()) if counter.exists() else 0
    is_limit_reached = runs >= int(os.environ["DAILY_LIMIT"])
    if is_limit_reached:
        _LOGGER.info("Daily limit reached.")
        raise SystemExit

    email = call_api("GET", _USER_ENDPOINT)["email"]
    candidate = next(_find_candidates(email), None)
    if not candidate:
        raise SystemExit

    counter.parent.mkdir(parents=True, exist_ok=True)
    counter.write_text(str(runs + 1))

    card_id, lists, board_detail = candidate
    card = call_api("GET", _CARD_ENDPOINT.format(card_id=card_id))
    _LOGGER.info("Card %s: %s", card_id, card["title"])
    prompt = _build_prompt(card, board_detail, email)

    processing_list_id = lists["KAN_PROCESSING_LIST"]
    if processing_list_id:
        _move_card(card_id, processing_list_id)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
        work_dir = Path(work)

        try:
            summary = _run_agent(work_dir, prompt)
            _add_comment(card_id, summary)
            _upload_files(card_id, work_dir / "output" / "files")
        except RuntimeError as error:
            _LOGGER.error("Card %s failed: %s", card_id, error)
            _add_comment(card_id, f"{os.environ['AGENT_NAME']} failed: {error}.")

    _move_card(card_id, lists["KAN_OUTPUT_LIST"])
