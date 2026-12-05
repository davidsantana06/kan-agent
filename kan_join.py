import logging
import sys

import requests

from kan_agent import _call_api

_ACCEPT_ENDPOINT = "/invites/accept"
_LOGGER = logging.getLogger(__name__)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    if len(sys.argv) != 2:
        raise SystemExit("Usage: kan_join.py <invite link or code>")

    code = sys.argv[1].rstrip("/").rsplit("/", 1)[-1]
    try:
        result = _call_api("POST", _ACCEPT_ENDPOINT, json={"inviteCode": code})
    except requests.HTTPError as error:
        raise SystemExit(f"Kan refused the invite: {error.response.text}")

    _LOGGER.info("Joined workspace %s.", result.get("workspaceSlug") or code)
