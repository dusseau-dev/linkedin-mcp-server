"""Comment-engagement tools — fetch reactors and repliers on a specific comment."""

from __future__ import annotations

import logging
from typing import Any

from fastmcp import Context, FastMCP

from linkedin_mcp_server.constants import TOOL_TIMEOUT_SECONDS
from linkedin_mcp_server.core.exceptions import AuthenticationError
from linkedin_mcp_server.core.voyager import voyager_get
from linkedin_mcp_server.dependencies import (
    get_ready_browser,
    handle_auth_error,
)
from linkedin_mcp_server.error_handler import raise_tool_error

logger = logging.getLogger(__name__)


def register_engagement_tools(mcp: FastMCP) -> None:
    """Register comment-engagement tools."""

    @mcp.tool(
        timeout=TOOL_TIMEOUT_SECONDS,
        title="Get Comment Engagement",
        annotations={"readOnlyHint": True, "openWorldHint": True},
        tags={"engagement", "scraping"},
    )
    async def get_comment_engagement(
        comment_urn: str,
        ctx: Context,
        include_raw: bool = False,
    ) -> dict[str, Any]:
        """Fetch reactors and repliers on a specific LinkedIn comment.

        Calls LinkedIn's Voyager API directly using the active session cookies.
        Use the comment URN, e.g.
        ``urn:li:comment:(activity:7263451234567890123,7263451234567890124)``.

        Args:
            comment_urn: The full comment URN.
            ctx: FastMCP context for progress reporting.
            include_raw: If True, also return the raw Voyager responses under
                ``_raw``. Useful while validating field paths against a real
                session.

        Returns:
            Dict with:
                comment_urn: echo of input
                engagers: list of dicts with keys
                    name, headline, profileUrl, pictureUrl,
                    engagementType (one of: like, celebrate, support, love,
                                  insightful, funny, reply),
                    replyText (only on replies)
        """
        try:
            browser = await get_ready_browser(
                ctx, tool_name="get_comment_engagement"
            )

            await ctx.report_progress(
                progress=0, total=100, message="Fetching reactions"
            )
            reactions = await voyager_get(
                browser,
                "/feed/reactions",
                {
                    "count": 100,
                    "q": "reactionType",
                    "threadUrn": comment_urn,
                },
            )

            await ctx.report_progress(
                progress=50, total=100, message="Fetching replies"
            )
            replies = await voyager_get(
                browser,
                "/feed/comments",
                {
                    "q": "comments",
                    "numReplies": 100,
                    "parentCommentUrn": comment_urn,
                },
            )

            engagers = _normalize_reactions(reactions) + _normalize_replies(replies)

            await ctx.report_progress(progress=100, total=100, message="Complete")

            result: dict[str, Any] = {
                "comment_urn": comment_urn,
                "engagers": engagers,
            }
            if include_raw:
                result["_raw"] = {"reactions": reactions, "replies": replies}
            return result

        except AuthenticationError as e:
            try:
                await handle_auth_error(e, ctx)
            except Exception as relogin_exc:
                raise_tool_error(relogin_exc, "get_comment_engagement")
        except Exception as e:
            raise_tool_error(e, "get_comment_engagement")  # NoReturn


def _index_profiles(included: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Build a urn -> miniProfile dict from a Voyager normalized 'included' list."""
    by_urn: dict[str, dict[str, Any]] = {}
    for item in included:
        type_str = str(item.get("$type", ""))
        if "MiniProfile" not in type_str and "fs_miniProfile" not in type_str:
            continue
        urn = item.get("entityUrn") or item.get("objectUrn")
        if urn:
            by_urn[urn] = item
    return by_urn


def _profile_to_engager(profile: dict[str, Any]) -> dict[str, Any]:
    first = profile.get("firstName") or ""
    last = profile.get("lastName") or ""
    name = f"{first} {last}".strip() or None
    headline = profile.get("occupation")
    slug = profile.get("publicIdentifier")
    profile_url = f"https://www.linkedin.com/in/{slug}/" if slug else None

    picture: str | None = None
    pic_obj = profile.get("picture") or {}
    root = pic_obj.get("rootUrl")
    artifacts = pic_obj.get("artifacts") or []
    if root and artifacts:
        # Pick the largest artifact for crispness.
        largest = max(
            artifacts,
            key=lambda a: a.get("width", 0) if isinstance(a, dict) else 0,
        )
        seg = largest.get("fileIdentifyingUrlPathSegment") if isinstance(largest, dict) else None
        if seg:
            picture = root + seg

    return {
        "name": name,
        "headline": headline,
        "profileUrl": profile_url,
        "pictureUrl": picture,
    }


def _fallback_lockup(lockup: dict[str, Any]) -> dict[str, Any]:
    """Pull engager fields when no included MiniProfile is present."""
    title = (lockup.get("title") or {}).get("text")
    subtitle = (lockup.get("subtitle") or {}).get("text")
    nav_url = lockup.get("navigationUrl")
    return {
        "name": title or None,
        "headline": subtitle or None,
        "profileUrl": nav_url or None,
        "pictureUrl": None,
    }


def _normalize_reactions(response: dict[str, Any]) -> list[dict[str, Any]]:
    elements = (response.get("data") or {}).get("elements") or response.get("elements") or []
    included = response.get("included") or []
    profiles = _index_profiles(included)

    out: list[dict[str, Any]] = []
    for el in elements:
        reaction_type = str(el.get("reactionType") or "like").lower()
        lockup = el.get("reactorLockup") or {}
        mini_ref = lockup.get("*miniProfile") or el.get("*reactor")
        profile = profiles.get(mini_ref) if mini_ref else None

        engager = (
            _profile_to_engager(profile) if profile else _fallback_lockup(lockup)
        )
        engager["engagementType"] = reaction_type
        out.append(engager)
    return out


def _normalize_replies(response: dict[str, Any]) -> list[dict[str, Any]]:
    elements = (response.get("data") or {}).get("elements") or response.get("elements") or []
    included = response.get("included") or []
    profiles = _index_profiles(included)

    out: list[dict[str, Any]] = []
    for el in elements:
        commenter = el.get("commenter") or {}
        mini_ref = commenter.get("*miniProfile")
        profile = profiles.get(mini_ref) if mini_ref else None

        commentary = el.get("commentary") or el.get("commentV2") or {}
        text = commentary.get("text") if isinstance(commentary, dict) else None

        engager = (
            _profile_to_engager(profile) if profile else _fallback_lockup(commenter)
        )
        engager["engagementType"] = "reply"
        engager["replyText"] = text
        out.append(engager)
    return out
