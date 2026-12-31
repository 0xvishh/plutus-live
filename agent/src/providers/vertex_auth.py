"""Gemini via Vertex AI: service-account token minting.

Vertex AI's OpenAI-compatible endpoint takes a Bearer *access token*, not the
service-account JSON key itself. Access tokens are minted with the standard
JWT bearer grant (RFC 7523): sign a short-lived JWT with the service
account's private key, exchange it at the account's own ``token_uri`` for an
access token good for about an hour.

No ``google-auth`` dependency: ``PyJWT`` (pulled in transitively via
authlib/ccxt) and ``cryptography`` (a direct dependency) are already enough
to sign the RS256 assertion, and ``urllib`` handles the token-endpoint POST.

Tokens are cached per ADC path and refreshed 5 minutes before expiry, so a
hot request path costs a dict lookup, not a JWT mint + network round trip.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import jwt

_TOKEN_SCOPE = "https://www.googleapis.com/auth/cloud-platform"
_TOKEN_LIFETIME_SECONDS = 3600
_REFRESH_SKEW_SECONDS = 300
_REQUIRED_FIELDS = ("client_email", "private_key", "token_uri")

# adc_path -> (access_token, expires_at_epoch_seconds). Module-level so every
# build_llm() call in the process shares one cache instead of minting a fresh
# token per request.
#
# ponytail: mutated without a lock. Two concurrent cold requests for the same
# adc_path can both miss the cache and each mint a token (wasted round-trip,
# last write wins) — dict writes are GIL-atomic so this never corrupts the
# cache, either token stored is valid. Not worth a lock at hourly refresh
# frequency; add one (or a per-key asyncio.Lock) if request concurrency ever
# makes the wasted mints costly.
_token_cache: dict[str, tuple[str, float]] = {}


class VertexCredentialError(RuntimeError):
    """The configured Vertex AI service-account credential can't be used.

    Raised at client-construction time — before any request goes out — so a
    caller sees a named, actionable error and can fail over to the next
    configured provider instead of 500ing every request behind it.
    """


def _read_service_account(adc_path: str) -> dict[str, Any]:
    """Load and validate the service-account JSON at ``adc_path``."""
    if not adc_path:
        raise VertexCredentialError(
            "GOOGLE_APPLICATION_CREDENTIALS is not set. Point it at a GCP "
            "service-account JSON key file to use the vertex provider."
        )
    try:
        with open(adc_path, "rb") as handle:
            raw = handle.read()
    except FileNotFoundError as exc:
        raise VertexCredentialError(
            f"Vertex AI credential file not found at {adc_path!r}. Set "
            "GOOGLE_APPLICATION_CREDENTIALS to a valid GCP service-account "
            "JSON key path."
        ) from exc
    except PermissionError as exc:
        raise VertexCredentialError(
            f"Vertex AI credential file at {adc_path!r} is not readable by "
            "this process (permission denied). Fix its permissions — e.g. "
            "`chmod 640` and make sure the service user's group owns it — "
            "then restart."
        ) from exc
    except OSError as exc:
        raise VertexCredentialError(
            f"Vertex AI credential file at {adc_path!r} could not be read: {exc}."
        ) from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise VertexCredentialError(
            f"Vertex AI credential file at {adc_path!r} is not valid JSON: {exc}."
        ) from exc

    missing = [key for key in _REQUIRED_FIELDS if not data.get(key)]
    if missing:
        raise VertexCredentialError(
            f"Vertex AI credential file at {adc_path!r} is missing required "
            f"service-account field(s): {', '.join(missing)}."
        )
    return data


def _exchange_jwt_for_token(token_uri: str, assertion: str) -> dict[str, Any]:
    """POST the signed JWT bearer assertion to ``token_uri`` for an access token.

    Isolated from ``_mint_new_token`` so tests can stub the network call
    without mocking ``urllib`` internals.
    """
    body = urllib.parse.urlencode(
        {
            "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
            "assertion": assertion,
        }
    ).encode("ascii")
    request = urllib.request.Request(
        token_uri,
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")
        raise VertexCredentialError(
            f"Vertex AI token exchange at {token_uri!r} failed ({exc.code}): {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise VertexCredentialError(
            f"Vertex AI token exchange at {token_uri!r} failed: {exc.reason}"
        ) from exc


def _mint_new_token(adc_path: str) -> tuple[str, float]:
    account = _read_service_account(adc_path)
    now = int(time.time())
    claims = {
        "iss": account["client_email"],
        "scope": _TOKEN_SCOPE,
        "aud": account["token_uri"],
        "iat": now,
        "exp": now + _TOKEN_LIFETIME_SECONDS,
    }
    assertion = jwt.encode(claims, account["private_key"], algorithm="RS256")

    payload = _exchange_jwt_for_token(account["token_uri"], assertion)
    access_token = payload.get("access_token")
    if not access_token:
        raise VertexCredentialError(
            f"Vertex AI token exchange at {account['token_uri']!r} returned no "
            "access_token."
        )
    expires_in = payload.get("expires_in", _TOKEN_LIFETIME_SECONDS)
    return access_token, time.time() + float(expires_in)


def mint_vertex_token(adc_path: str) -> str:
    """Return a cached or freshly minted Vertex AI access token for ``adc_path``.

    Cached per ADC path and refreshed once the cached token is within 5
    minutes of expiry (Google-issued tokens live ~1 hour). Raises
    ``VertexCredentialError`` when the credential file is missing, unreadable,
    malformed, or the token exchange itself fails.
    """
    cached = _token_cache.get(adc_path)
    if cached is not None:
        token, expires_at = cached
        if time.time() < expires_at - _REFRESH_SKEW_SECONDS:
            return token
    token, expires_at = _mint_new_token(adc_path)
    _token_cache[adc_path] = (token, expires_at)
    return token


def vertex_base_url(project: str, location: str) -> str:
    """Return the Vertex AI OpenAI-compatible chat-completions base URL.

    ``location="global"`` uses the unprefixed ``aiplatform.googleapis.com``
    host; any other location prefixes the host with the region, per Vertex's
    routing rules. The OpenAI SDK appends ``/chat/completions`` itself, so
    this stops at ``.../endpoints/openapi`` like every other provider's
    ``base_url``.
    """
    normalized_location = (location or "global").strip() or "global"
    host = (
        "aiplatform.googleapis.com"
        if normalized_location == "global"
        else f"{normalized_location}-aiplatform.googleapis.com"
    )
    return (
        f"https://{host}/v1/projects/{project}/locations/"
        f"{normalized_location}/endpoints/openapi"
    )
