"""Forgot / reset password: no enumeration, hashed single-use expiring tokens, rate limits, senders."""
import re
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select, update

from app.core.config import ConfigError, Settings, settings
from app.database.connection import async_session
from app.models import PasswordResetToken
from app.services import email_service, password_reset_service
from tests.helpers import register


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    async def capture(email):
        sent.append(email)
        return True

    monkeypatch.setattr(email_service, "send_email", capture)
    return sent


def token_from(email) -> str:
    match = re.search(r"/reset-password#token=([A-Za-z0-9_\-]+)", email.text)
    assert match, email.text
    return match.group(1)


async def forgot(client, email, ip="1.1.1.1"):
    return await client.post("/api/auth/forgot-password", json={"email": email}, headers={"X-Forwarded-For": ip})


async def reset(client, token, password="brand new password", ip="1.1.1.1"):
    return await client.post(
        "/api/auth/reset-password", json={"token": token, "password": password}, headers={"X-Forwarded-For": ip}
    )


async def login(client, email, password):
    return await client.post("/api/auth/login", data={"username": email, "password": password})


async def test_full_reset_flow_signs_out_old_sessions(client, outbox):
    old_headers = await register(client, "alice@example.com", name="Alice Smith")
    r = await forgot(client, "  ALICE@example.com ")
    assert r.status_code == 202
    assert len(outbox) == 1 and outbox[0].to == "alice@example.com"
    assert "Hi Alice" in outbox[0].text
    token = token_from(outbox[0])

    r = await reset(client, token)
    assert r.status_code == 200, r.text
    assert (await login(client, "alice@example.com", "correct horse battery")).status_code == 401
    assert (await login(client, "alice@example.com", "brand new password")).status_code == 200
    # Existing sessions are revoked.
    assert (await client.get("/api/auth/me", headers=old_headers)).status_code == 401


async def test_unknown_email_gets_identical_answer_and_no_email(client, outbox):
    await register(client, "bob@example.com")
    known = await forgot(client, "bob@example.com")
    unknown = await forgot(client, "nobody@example.com", ip="2.2.2.2")
    assert known.status_code == unknown.status_code == 202
    assert known.json()["detail"] == unknown.json()["detail"]
    assert [e.to for e in outbox] == ["bob@example.com"]


async def test_disabled_account_gets_no_email(client, outbox):
    from app.models import User

    await register(client, "off@example.com")
    async with async_session() as db:
        await db.execute(update(User).values(is_active=False))
        await db.commit()
    assert (await forgot(client, "off@example.com")).status_code == 202
    assert outbox == []


async def test_token_is_stored_hashed(client, outbox):
    await register(client, "hash@example.com")
    await forgot(client, "hash@example.com")
    token = token_from(outbox[0])
    async with async_session() as db:
        rows = (await db.execute(select(PasswordResetToken))).scalars().all()
    assert len(rows) == 1
    assert rows[0].token_hash == password_reset_service.hash_token(token) != token
    assert len(token) >= 40  # 256 bits of randomness


async def test_token_works_once(client, outbox):
    await register(client, "once@example.com")
    await forgot(client, "once@example.com")
    token = token_from(outbox[0])
    assert (await reset(client, token)).status_code == 200
    second = await reset(client, token, password="another password")
    assert second.status_code == 400
    assert "invalid or has expired" in second.json()["detail"]


async def test_expired_token_rejected(client, outbox):
    await register(client, "late@example.com")
    await forgot(client, "late@example.com")
    token = token_from(outbox[0])
    async with async_session() as db:
        await db.execute(
            update(PasswordResetToken).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
        )
        await db.commit()
    assert (await reset(client, token)).status_code == 400
    assert (await login(client, "late@example.com", "correct horse battery")).status_code == 200


async def test_new_request_retires_older_links(client, outbox):
    await register(client, "two@example.com")
    await forgot(client, "two@example.com")
    await forgot(client, "two@example.com")
    first, second = token_from(outbox[0]), token_from(outbox[1])
    assert (await reset(client, first)).status_code == 400
    assert (await reset(client, second)).status_code == 200


async def test_bad_tokens_and_weak_passwords(client, outbox):
    await register(client, "val@example.com")
    assert (await reset(client, "not-a-real-token")).status_code == 400
    assert (await reset(client, "x" * 500)).status_code == 422
    await forgot(client, "val@example.com")
    token = token_from(outbox[0])
    assert (await reset(client, token, password="short")).status_code == 422
    assert (await reset(client, token, password="        ")).status_code == 422
    assert (await reset(client, token, password="é" * 40)).status_code == 422  # > 72 bytes
    # Failed validation did not consume the token.
    assert (await reset(client, token)).status_code == 200


async def test_forgot_rejects_malformed_email(client, outbox):
    assert (await forgot(client, "not-an-email")).status_code == 422


async def test_forgot_rate_limited_per_ip(client, outbox):
    for _ in range(settings.FORGOT_PASSWORD_IP_RATE_CAPACITY):
        assert (await forgot(client, "x@example.com", ip="9.9.9.9")).status_code == 202
    r = await forgot(client, "x@example.com", ip="9.9.9.9")
    assert r.status_code == 429 and "Retry-After" in r.headers


async def test_per_address_limit_is_silent(client, outbox):
    await register(client, "flood@example.com")
    for i in range(settings.FORGOT_PASSWORD_EMAIL_RATE_CAPACITY + 2):
        r = await forgot(client, "flood@example.com", ip=f"10.0.0.{i}")
        assert r.status_code == 202
    assert len(outbox) == settings.FORGOT_PASSWORD_EMAIL_RATE_CAPACITY


async def test_reset_rate_limited_per_ip(client, outbox):
    for _ in range(settings.RESET_PASSWORD_IP_RATE_CAPACITY):
        assert (await reset(client, "guess", ip="7.7.7.7")).status_code == 400
    assert (await reset(client, "guess", ip="7.7.7.7")).status_code == 429


async def test_link_uses_fragment_and_frontend_url(monkeypatch):
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://app.example.com/")
    assert password_reset_service.reset_link("abc") == "https://app.example.com/reset-password#token=abc"


async def test_email_html_escapes_name():
    from app.models import User

    user = User(id=1, email="a@b.co", full_name="<script>x</script>", hashed_password="x")
    msg = password_reset_service._build_email(user, "https://app.example.com/reset-password#token=t")
    assert "<script>" not in msg.html


async def test_console_sender_in_development(monkeypatch, caplog):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "")
    assert settings.email_provider == "console"  # testing env behaves like development
    ok = await email_service.send_email(email_service.Email("a@b.co", "s", "body", "<p>body</p>"))
    assert ok


async def test_unconfigured_production_sends_nothing(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert settings.email_provider == ""
    assert await email_service.send_email(email_service.Email("a@b.co", "s", "t", "h")) is False


async def test_sender_failure_is_swallowed(monkeypatch, caplog):
    async def boom(email):
        raise RuntimeError("smtp password=hunter2")

    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setitem(email_service._SENDERS, "smtp", boom)
    assert await email_service.send_email(email_service.Email("a@b.co", "s", "t", "h")) is False
    assert "hunter2" not in caplog.text


async def test_resend_sender_posts_expected_payload(monkeypatch):
    import httpx

    seen = {}

    def handler(request: httpx.Request):
        seen["auth"] = request.headers["authorization"]
        seen["json"] = request.read()
        return httpx.Response(200, json={"id": "1"})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_test")
    monkeypatch.setattr(settings, "EMAIL_FROM", "neurodocs <no-reply@example.com>")
    assert await email_service.send_email(email_service.Email("a@b.co", "Subj", "t", "h"))
    assert seen["auth"] == "Bearer re_test"
    assert b'"to":["a@b.co"]' in seen["json"]


def test_config_validation_for_email():
    base = dict(
        ENVIRONMENT="production", SECRET_KEY="k" * 40, GOOGLE_API_KEY="g", ALLOWED_ORIGINS="https://app.example.com"
    )
    with pytest.raises(ConfigError, match="console"):
        Settings(**base, EMAIL_PROVIDER="console").validate_for_startup()
    with pytest.raises(ConfigError, match="RESEND_API_KEY"):
        Settings(**base, EMAIL_PROVIDER="resend").validate_for_startup()
    with pytest.raises(ConfigError, match="SMTP_HOST"):
        Settings(**base, EMAIL_PROVIDER="smtp", EMAIL_FROM="a@b.co").validate_for_startup()
    with pytest.raises(ConfigError, match="FRONTEND_URL"):
        Settings(**base, FRONTEND_URL="http://app.example.com").validate_for_startup()
    s = Settings(**base)
    assert s.frontend_url == "https://app.example.com" and s.email_provider == ""


async def test_readiness_reports_email_without_failing(client, monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "")
    r = await client.get("/api/health/ready")
    assert r.json()["features"] == {"password_reset_email": False}  # console sender doesn't count
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    r = await client.get("/api/health/ready")
    assert r.json()["features"] == {"password_reset_email": True}
    assert "re_" not in r.text
