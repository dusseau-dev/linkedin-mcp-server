"""Voyager API helper — reuses the active Patchright BrowserContext cookie jar.

LinkedIn's Voyager is the internal JSON API the web UI uses. Authenticated
calls only need the cookies the persistent context already holds, plus a
``csrf-token`` header derived from ``JSESSIONID``.
"""

from __future__ import annotations

import logging
from typing import Any
from urllib.parse import quote

from .browser import BrowserManager
from .exceptions import AuthenticationError, NetworkError

logger = logging.getLogger(__name__)

VOYAGER_BASE = "https://www.linkedin.com/voyager/api"


def _encode(value: Any) -> str:
    # Keep URN delimiters raw; LinkedIn's web UI sends them un-escaped and
    # some Voyager endpoints reject percent-encoded variants.
    return quote(str(value), safe=":(),")


def _build_url(path: str, params: dict[str, Any] | None) -> str:
    if not params:
        return VOYAGER_BASE + path
    qs = "&".join(f"{k}={_encode(v)}" for k, v in params.items())
    return f"{VOYAGER_BASE}{path}?{qs}"


async def voyager_get(
    browser: BrowserManager,
    path: str,
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """GET a Voyager endpoint with the cookies + CSRF derived from the context.

    Args:
        browser: Authenticated ``BrowserManager``.
        path: Path under ``/voyager/api`` (e.g. ``"/feed/reactions"``).
        params: Query params. URN-bearing values are passed raw.

    Raises:
        AuthenticationError: 401/403.
        NetworkError: other non-2xx.
    """
    cookies = await browser.context.cookies()
    jsessionid = next(
        (c["value"].strip('"') for c in cookies if c.get("name") == "JSESSIONID"),
        None,
    )
    if not jsessionid:
        raise AuthenticationError(
            "JSESSIONID cookie missing; session is not authenticated"
        )

    url = _build_url(path, params)
    headers = {
        "csrf-token": jsessionid,
        "x-restli-protocol-version": "2.0.0",
        "x-li-lang": "en_US",
        "accept": "application/vnd.linkedin.normalized+json+2.1",
    }

    logger.debug("voyager GET %s", url)
    response = await browser.context.request.get(url, headers=headers)
    status = response.status

    if status in (401, 403):
        raise AuthenticationError(f"Voyager {path} returned {status}")
    if status >= 400:
        body = await response.text()
        raise NetworkError(f"Voyager {path} returned {status}: {body[:200]}")

    return await response.json()
