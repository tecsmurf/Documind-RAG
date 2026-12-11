"""
Password reset
==============

1. ``request_reset(email)`` (run after the response is sent, so response time
   never depends on whether the account exists): for an active account, retire
   its earlier unused links, create a new random token, store only its SHA-256
   hash with an expiry, and email the link.
2. ``reset_password(db, token, new_password)``: atomically claim the token
   (unused + unexpired), set the new bcrypt hash, bump token_version so every
   existing session is signed out, and retire the account's other links.

Tokens are 256-bit random values (secrets.token_urlsafe(32)). The link puts the
token in the URL fragment (#token=...), which browsers never send to servers or
in Referer headers.
"""
import hashlib
import html
import logging
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import security
from app.core.config import settings
from app.database.connection import async_session
from app.models import PasswordResetToken, User
from app.services import auth_service, email_service

logger = logging.getLogger("documind.password_reset")

MAX_TOKEN_CHARS = 128


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def reset_link(token: str) -> str:
    return f"{settings.frontend_url}/reset-password#token={token}"


def _build_email(user: User, link: str) -> email_service.Email:
    minutes = settings.PASSWORD_RESET_TOKEN_MINUTES
    name = user.full_name.split()[0] if user.full_name.strip() else "there"
    text = (
        f"Hi {name},\n\n"
        "Someone asked to reset the password for your neurodocs account. "
        f"Open this link within {minutes} minutes to choose a new password:\n\n"
        f"{link}\n\n"
        "The link works once. If you didn't ask for this, you can ignore this email; "
        "your password stays the same.\n"
    )
    safe_name, safe_link = html.escape(name), html.escape(link, quote=True)
    body = f"""<!doctype html>
<html><body style="margin:0;padding:24px;background:#F0F9FF;font-family:Inter,Segoe UI,Arial,sans-serif;color:#0F172A">
  <table role="presentation" width="100%" style="max-width:480px;margin:0 auto;background:#FFFFFF;border-radius:16px;border:1px solid #BAE6FD;padding:32px">
    <tr><td>
      <p style="margin:0 0 4px;font-size:20px;font-weight:800;color:#0284C7">neurodocs</p>
      <h1 style="margin:16px 0 8px;font-size:20px">Reset your password</h1>
      <p style="margin:0 0 20px;line-height:1.55;color:#334155">Hi {safe_name}, someone asked to reset the password for your account.
      This link works once and expires in {minutes} minutes.</p>
      <p style="margin:0 0 24px"><a href="{safe_link}" style="display:inline-block;padding:12px 22px;border-radius:12px;background:#0EA5E9;color:#FFFFFF;font-weight:700;text-decoration:none">Choose a new password</a></p>
      <p style="margin:0 0 8px;font-size:13px;color:#64748B">Or paste this link into your browser:</p>
      <p style="margin:0 0 24px;font-size:13px;word-break:break-all"><a href="{safe_link}" style="color:#0284C7">{safe_link}</a></p>
      <p style="margin:0;font-size:13px;color:#64748B">Didn't ask for this? Ignore this email and your password stays the same.</p>
    </td></tr>
  </table>
</body></html>"""
    return email_service.Email(to=user.email, subject="Reset your neurodocs password", text=text, html=body)


async def create_reset_token(db: AsyncSession, user: User) -> str:
    """Retire earlier unused links for this user and return a new raw token."""
    now = _now()
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user.id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    token = secrets.token_urlsafe(32)
    db.add(
        PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(token),
            created_at=now,
            expires_at=now + timedelta(minutes=settings.PASSWORD_RESET_TOKEN_MINUTES),
        )
    )
    await db.flush()
    return token


async def request_reset(email: str) -> None:
    """Background job. Silent for unknown or disabled accounts."""
    try:
        async with async_session() as db:
            user = await auth_service.get_user_by_email(db, email)
            if user is None or not user.is_active:
                return
            token = await create_reset_token(db, user)
            await db.commit()
            message = _build_email(user, reset_link(token))
        if not settings.frontend_url:
            logger.warning("Password reset email not sent: set FRONTEND_URL or ALLOWED_ORIGINS.")
            return
        await email_service.send_email(message)
    except Exception:  # noqa: BLE001 - background task; log without the token
        logger.exception("Password reset request failed")


async def reset_password(db: AsyncSession, token: str, new_password: str) -> bool:
    """Returns True when the password was changed. Every failure looks the same."""
    if not token or len(token) > MAX_TOKEN_CHARS:
        return False
    now = _now()
    claimed = await db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == hash_token(token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .values(used_at=now)
        .returning(PasswordResetToken.user_id)
    )
    user_id = claimed.scalar_one_or_none()
    if user_id is None:
        return False
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one_or_none()
    if user is None or not user.is_active:
        return False
    user.hashed_password = security.hash_password(new_password)
    user.token_version = user.token_version + 1  # signs out every existing session
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )
    await db.flush()
    return True
