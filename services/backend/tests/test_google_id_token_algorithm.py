import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.external_auth.providers import google


@pytest.mark.asyncio
async def test_google_accepts_valid_rs256_and_checks_claims(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk["kid"] = "test-key"

    async def keys(force_refresh=False):
        return [jwk]

    monkeypatch.setattr(google, "_get_jwks", keys)
    claims = {"sub": "subject", "aud": "client", "iss": google._ISSUER, "exp": int(time.time()) + 60}
    token = jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "test-key"})
    assert (await google._verify_id_token(token, "client"))["sub"] == "subject"
    with pytest.raises(jwt.InvalidAudienceError):
        await google._verify_id_token(token, "different-client")


@pytest.mark.asyncio
@pytest.mark.parametrize("algorithm", ["HS256", "none"])
async def test_google_rejects_untrusted_algorithm_before_fetching_keys(monkeypatch, algorithm):
    async def keys(force_refresh=False):
        pytest.fail("unsupported algorithms must not fetch keys")

    monkeypatch.setattr(google, "_get_jwks", keys)
    token = jwt.encode({"sub": "subject"}, "secret" if algorithm == "HS256" else "", algorithm=algorithm)
    with pytest.raises(ValueError, match="unsupported Google id_token signing algorithm"):
        await google._verify_id_token(token, "client")
