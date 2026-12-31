"""Coverage for Gemini-via-Vertex service-account token minting.

Every credential is a throwaway RSA keypair generated in-test and written to
``tmp_path`` — never a real service-account file. Every token exchange is
stubbed via ``_exchange_jwt_for_token`` — no real network call is made.
"""

from __future__ import annotations

import json
import os
import time

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from src.providers import vertex_auth


@pytest.fixture(autouse=True)
def _clear_token_cache():
    vertex_auth._token_cache.clear()
    yield
    vertex_auth._token_cache.clear()


def _write_adc(tmp_path, *, token_uri: str = "https://oauth2.example.test/token") -> str:
    """Write a throwaway service-account JSON with a freshly generated RSA key."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    adc_path = tmp_path / "adc.json"
    adc_path.write_text(
        json.dumps(
            {
                "type": "service_account",
                "client_email": "vertex-test@example-project.iam.gserviceaccount.com",
                "private_key": private_pem,
                "token_uri": token_uri,
            }
        )
    )
    return str(adc_path)


def test_mints_a_token_and_caches_it_until_near_expiry(tmp_path, monkeypatch):
    adc_path = _write_adc(tmp_path)
    calls: list[tuple[str, str]] = []

    def fake_exchange(token_uri: str, assertion: str) -> dict:
        calls.append((token_uri, assertion))
        return {"access_token": "token-1", "expires_in": 3600}

    monkeypatch.setattr(vertex_auth, "_exchange_jwt_for_token", fake_exchange)

    first = vertex_auth.mint_vertex_token(adc_path)
    second = vertex_auth.mint_vertex_token(adc_path)

    assert first == "token-1"
    assert second == "token-1"
    # A JWT minted per request would hammer the token endpoint on every call;
    # the cache must serve the second call for free.
    assert len(calls) == 1


def test_refreshes_once_the_cached_token_is_within_the_skew_window(tmp_path, monkeypatch):
    adc_path = _write_adc(tmp_path)
    responses = iter(
        [
            {"access_token": "token-1", "expires_in": 3600},
            {"access_token": "token-2", "expires_in": 3600},
        ]
    )
    monkeypatch.setattr(
        vertex_auth, "_exchange_jwt_for_token", lambda *_args: next(responses)
    )

    first = vertex_auth.mint_vertex_token(adc_path)
    # Move the cached expiry inside the 5-minute refresh skew window without
    # waiting a real hour.
    token, _expires_at = vertex_auth._token_cache[adc_path]
    vertex_auth._token_cache[adc_path] = (token, time.time() + 60)

    second = vertex_auth.mint_vertex_token(adc_path)

    assert first == "token-1"
    assert second == "token-2"


def test_global_location_uses_the_unprefixed_host():
    url = vertex_auth.vertex_base_url("my-project", "global")

    assert url == (
        "https://aiplatform.googleapis.com/v1/projects/my-project/"
        "locations/global/endpoints/openapi"
    )


def test_regional_location_uses_the_prefixed_host():
    url = vertex_auth.vertex_base_url("my-project", "us-central1")

    assert url == (
        "https://us-central1-aiplatform.googleapis.com/v1/projects/my-project/"
        "locations/us-central1/endpoints/openapi"
    )


def test_missing_credential_file_raises_a_named_error(tmp_path):
    missing_path = str(tmp_path / "does-not-exist.json")

    with pytest.raises(vertex_auth.VertexCredentialError, match="not found"):
        vertex_auth.mint_vertex_token(missing_path)


def test_unreadable_credential_file_raises_rather_than_silently_failing(tmp_path):
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        pytest.skip("root bypasses file permission checks")

    adc_path = _write_adc(tmp_path)
    os.chmod(adc_path, 0o000)
    try:
        with pytest.raises(
            vertex_auth.VertexCredentialError, match="permission denied"
        ):
            vertex_auth.mint_vertex_token(adc_path)
    finally:
        os.chmod(adc_path, 0o600)
