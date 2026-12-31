"""An allowlisted browser origin may make state-changing requests.

Found live on clawger.com: the SPA is served from its own domain and calls
api.clawger.com. Reads returned 200, but every POST returned
403 "Cross-site request denied" -- the browser sends
Sec-Fetch-Site: cross-site and the Origin never matches the API host.

Symptoms: "Run now" failed with an auth error naming a Settings page that no
longer exists, and /auth/sse-ticket 403'd, so the event stream could never
connect and the UI sat in a permanent "reconnecting" state.

The allowlist is the same one CORS already uses. An origin trusted for
credentialed cross-origin reads is trusted to write.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from src.api import security


class _Req:
    def __init__(self, headers: dict[str, str]):
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.url = type("U", (), {"hostname": "api.example.com", "port": None, "scheme": "https"})()


def _guard(headers, monkeypatch, allowlist="https://app.example.com"):
    monkeypatch.setenv("VIBE_TRADING_EXTRA_CORS_ORIGINS", allowlist)
    security._reject_cross_site_browser_request(_Req(headers))


def test_allowlisted_origin_may_post(monkeypatch):
    _guard(
        {"origin": "https://app.example.com", "sec-fetch-site": "cross-site"},
        monkeypatch,
    )  # must not raise


def test_trailing_slash_and_case_do_not_defeat_the_allowlist(monkeypatch):
    _guard({"origin": "https://APP.example.com/", "sec-fetch-site": "cross-site"}, monkeypatch)


def test_unlisted_cross_site_origin_is_still_rejected(monkeypatch):
    """The guard must stay a guard — this is the attack it exists to stop."""
    with pytest.raises(HTTPException) as excinfo:
        _guard(
            {"origin": "https://evil.example.com", "sec-fetch-site": "cross-site"},
            monkeypatch,
        )
    assert excinfo.value.status_code == 403


def test_cross_site_with_no_origin_is_still_rejected(monkeypatch):
    with pytest.raises(HTTPException):
        _guard({"sec-fetch-site": "cross-site"}, monkeypatch)


def test_empty_allowlist_blocks_everything_cross_site(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    with pytest.raises(HTTPException):
        _guard(
            {"origin": "https://app.example.com", "sec-fetch-site": "cross-site"},
            monkeypatch,
            allowlist="",
        )
