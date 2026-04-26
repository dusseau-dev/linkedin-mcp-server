"""Unit tests for the engagement normalization helpers and Voyager URL builder."""

from __future__ import annotations

from typing import Any

import pytest

from linkedin_mcp_server.core.voyager import _build_url, _encode
from linkedin_mcp_server.tools.engagement import (
    _fallback_lockup,
    _index_profiles,
    _normalize_reactions,
    _normalize_replies,
    _profile_to_engager,
)


class TestVoyagerUrlBuilder:
    def test_no_params(self) -> None:
        assert _build_url("/feed/reactions", None) == (
            "https://www.linkedin.com/voyager/api/feed/reactions"
        )

    def test_urn_delimiters_kept_raw(self) -> None:
        urn = "urn:li:comment:(activity:7263451234567890123,7263451234567890124)"
        url = _build_url(
            "/feed/reactions",
            {"count": 100, "q": "reactionType", "threadUrn": urn},
        )
        # ``:``, ``(``, ``)``, ``,`` must remain un-percent-encoded — Voyager
        # rejects encoded URN delimiters on some endpoints.
        assert urn in url
        assert "count=100" in url
        assert "q=reactionType" in url

    def test_encode_handles_spaces(self) -> None:
        assert "%20" in _encode("hello world")


class TestProfileIndexing:
    def test_indexes_only_mini_profiles(self) -> None:
        included: list[dict[str, Any]] = [
            {"$type": "com.linkedin.voyager.identity.shared.MiniProfile", "entityUrn": "urn:li:fs_miniProfile:ABC", "firstName": "Jane"},
            {"$type": "com.linkedin.voyager.feed.SocialDetail", "entityUrn": "urn:li:fs_socialDetail:XYZ"},
        ]
        idx = _index_profiles(included)
        assert "urn:li:fs_miniProfile:ABC" in idx
        assert "urn:li:fs_socialDetail:XYZ" not in idx

    def test_profile_to_engager_assembles_fields(self) -> None:
        profile = {
            "firstName": "Jane",
            "lastName": "Doe",
            "occupation": "Founder @ Acme",
            "publicIdentifier": "janedoe",
            "picture": {
                "rootUrl": "https://media.licdn.com/dms/image/foo/",
                "artifacts": [
                    {"width": 100, "fileIdentifyingUrlPathSegment": "small.jpg"},
                    {"width": 400, "fileIdentifyingUrlPathSegment": "large.jpg"},
                ],
            },
        }
        eng = _profile_to_engager(profile)
        assert eng == {
            "name": "Jane Doe",
            "headline": "Founder @ Acme",
            "profileUrl": "https://www.linkedin.com/in/janedoe/",
            "pictureUrl": "https://media.licdn.com/dms/image/foo/large.jpg",
        }

    def test_fallback_lockup_when_profile_missing(self) -> None:
        lockup = {
            "title": {"text": "Anonymous Reactor"},
            "subtitle": {"text": "VP at SomeCo"},
            "navigationUrl": "https://www.linkedin.com/in/anon/",
        }
        assert _fallback_lockup(lockup) == {
            "name": "Anonymous Reactor",
            "headline": "VP at SomeCo",
            "profileUrl": "https://www.linkedin.com/in/anon/",
            "pictureUrl": None,
        }


class TestNormalizeReactions:
    def test_basic_reaction_with_included_profile(self) -> None:
        response = {
            "elements": [
                {
                    "reactionType": "CELEBRATE",
                    "reactorLockup": {"*miniProfile": "urn:li:fs_miniProfile:JANE"},
                }
            ],
            "included": [
                {
                    "$type": "com.linkedin.voyager.identity.shared.MiniProfile",
                    "entityUrn": "urn:li:fs_miniProfile:JANE",
                    "firstName": "Jane",
                    "lastName": "Doe",
                    "publicIdentifier": "janedoe",
                    "occupation": "Founder",
                }
            ],
        }
        out = _normalize_reactions(response)
        assert len(out) == 1
        assert out[0]["engagementType"] == "celebrate"
        assert out[0]["name"] == "Jane Doe"
        assert out[0]["profileUrl"] == "https://www.linkedin.com/in/janedoe/"

    def test_reactor_without_included_profile_falls_back(self) -> None:
        response = {
            "elements": [
                {
                    "reactionType": "LIKE",
                    "reactorLockup": {
                        "title": {"text": "John Smith"},
                        "subtitle": {"text": "Engineer"},
                        "navigationUrl": "https://www.linkedin.com/in/jsmith/",
                    },
                }
            ],
            "included": [],
        }
        out = _normalize_reactions(response)
        assert out[0]["name"] == "John Smith"
        assert out[0]["headline"] == "Engineer"
        assert out[0]["engagementType"] == "like"

    def test_handles_data_wrapped_response(self) -> None:
        response = {"data": {"elements": []}, "included": []}
        assert _normalize_reactions(response) == []


class TestNormalizeReplies:
    def test_reply_with_text(self) -> None:
        response = {
            "elements": [
                {
                    "commenter": {"*miniProfile": "urn:li:fs_miniProfile:JANE"},
                    "commentary": {"text": "Great post!"},
                }
            ],
            "included": [
                {
                    "$type": "com.linkedin.voyager.identity.shared.MiniProfile",
                    "entityUrn": "urn:li:fs_miniProfile:JANE",
                    "firstName": "Jane",
                    "lastName": "Doe",
                    "publicIdentifier": "janedoe",
                }
            ],
        }
        out = _normalize_replies(response)
        assert out[0]["engagementType"] == "reply"
        assert out[0]["replyText"] == "Great post!"
        assert out[0]["name"] == "Jane Doe"

    def test_reply_with_v2_text_field(self) -> None:
        response = {
            "elements": [
                {
                    "commenter": {
                        "title": {"text": "Anon"},
                        "navigationUrl": "https://www.linkedin.com/in/anon/",
                    },
                    "commentV2": {"text": "Hi"},
                }
            ],
            "included": [],
        }
        out = _normalize_replies(response)
        assert out[0]["replyText"] == "Hi"
        assert out[0]["name"] == "Anon"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
