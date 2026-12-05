import logging
import sys

import requests

from kan_agent import call_api

_LOGGER = logging.getLogger(__name__)

_ACCEPT_ENDPOINT = "/invites/accept"


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    has_one_argument = len(sys.argv) == 2
    if not has_one_argument:
        raise SystemExit("Usage: kan_join.py <invite link or code>")

    link = sys.argv[1]
    code = link.rstrip("/").rsplit("/", 1)[-1]
    try:
        result = call_api("POST", _ACCEPT_ENDPOINT, json={"inviteCode": code})
    except requests.HTTPError as error:
        _LOGGER.error("Kan refused the invite: %s", error.response.text)
        raise SystemExit(1)

    _LOGGER.info("Joined workspace %s.", result.get("workspaceSlug") or code)
