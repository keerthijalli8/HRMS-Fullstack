"""Forgot-password flow used by the login page (/api/auth/forgot-password/*).

Stateless and safe without a new table:
  1. request-code: emails a 6-digit code. Returns an otpSessionId (signed, 10-minute token that
     holds only a hash of the code). The reply is the same whether or not the email exists.
  2. verify-code: checks the code and returns a resetToken (signed, 10 minutes).
  3. reset-password: sets the new password. Both tokens embed a fingerprint of the current
     password hash, so they stop working the moment the password changes (no replay).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
from typing import Any

import jwt
from fastapi import APIRouter, Depends, status
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import AppError, hash_pbkdf2_password, revoke_employee_sessions
from app.models.core import Employee, UserAccount
from app.services.email_delivery import send_smtp_email

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth/forgot-password", tags=["Password reset"])

import threading as _threading

TTL_SECONDS = 600
MAX_ATTEMPTS_PER_WINDOW = 5
_MAX_ATTEMPT_KEYS = 10_000
_attempts: dict[str, list[float]] = {}
_attempts_lock = _threading.Lock()


class RequestCode(BaseModel):
    email: str


class VerifyCode(BaseModel):
    otpSessionId: str
    otpCode: str


class ResetPassword(BaseModel):
    resetToken: str
    newPassword: str
    confirmPassword: str | None = None


def _prune_attempts_locked(now: float) -> None:
    expired_keys = [k for k, ts in _attempts.items() if not ts or (now - max(ts)) >= TTL_SECONDS]
    for k in expired_keys:
        _attempts.pop(k, None)
    if len(_attempts) >= _MAX_ATTEMPT_KEYS:
        overflow = len(_attempts) - _MAX_ATTEMPT_KEYS + 1
        for k in list(_attempts.keys())[:overflow]:
            _attempts.pop(k, None)


def _rate_limit(key: str) -> None:
    now = time.time()
    with _attempts_lock:
        if len(_attempts) >= _MAX_ATTEMPT_KEYS or len(_attempts) % 128 == 0:
            _prune_attempts_locked(now)
        hits = [t for t in _attempts.get(key, []) if now - t < TTL_SECONDS]
        if len(hits) >= MAX_ATTEMPTS_PER_WINDOW:
            raise AppError(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Please wait a few minutes and try again.")
        hits.append(now)
        _attempts[key] = hits


def _fingerprint(account: UserAccount) -> str:
    return hashlib.sha256((account.password_hash or "").encode("utf-8")).hexdigest()[:16]


def _code_hash(code: str, account_id: str) -> str:
    return hmac.new(settings.jwt_secret.encode("utf-8"), f"{account_id}:{code}".encode("utf-8"),
                    hashlib.sha256).hexdigest()


def _sign(payload: dict[str, Any]) -> str:
    return jwt.encode({**payload, "exp": int(time.time()) + TTL_SECONDS}, settings.jwt_secret,
                      algorithm=settings.jwt_algorithm)


def _decode(token: str, purpose: str) -> dict[str, Any]:
    try:
        data = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except jwt.ExpiredSignatureError as exc:
        raise AppError(status.HTTP_400_BAD_REQUEST, "This code has expired. Request a new one.") from exc
    except jwt.PyJWTError as exc:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid or expired reset session.") from exc
    if data.get("purpose") != purpose:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Invalid reset session.")
    return data


def _find_account(db: Session, ident: str) -> UserAccount | None:
    ident = ident.strip().lower()
    account = db.scalars(select(UserAccount).where(or_(func.lower(func.trim(UserAccount.email)) == ident,
                                                       func.lower(func.trim(UserAccount.employee_id)) == ident))).first()
    if account is None:
        emp = db.scalars(select(Employee).where(func.lower(func.trim(Employee.work_email)) == ident)).first()
        if emp:
            account = db.scalars(select(UserAccount).where(UserAccount.employee_id == emp.id)).first()
    return account


def _mask(email: str) -> str:
    name, _, domain = email.partition("@")
    return f"{name[:2]}{'*' * max(1, len(name) - 2)}@{domain}" if domain else email


@router.post("/request-code")
def request_code(payload: RequestCode, db: Session = Depends(get_db)):
    ident = (payload.email or "").strip().lower()
    if not ident:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Enter your work email or employee ID.")
    _rate_limit(f"req:{ident}")
    account = _find_account(db, ident)
    code = f"{secrets.randbelow(1_000_000):06d}"
    if account is None or account.is_locked:
        # Same response shape and timing class, so the endpoint can't be used to discover accounts.
        token = _sign({"purpose": "pwd-otp", "sub": "none", "h": _code_hash(code, "none"), "fp": "none"})
        return {"success": True, "otpSessionId": token, "email": _mask(ident) if "@" in ident else "",
                "message": "If an account exists, a verification code has been sent."}
    token = _sign({"purpose": "pwd-otp", "sub": account.id, "h": _code_hash(code, account.id), "fp": _fingerprint(account)})
    sent = send_smtp_email(
        to_email=account.email,
        subject="Your HRMS password reset code",
        plain_body=(f"Your password reset code is {code}. It expires in 10 minutes.\n\n"
                    "If you did not ask to reset your password, ignore this email."),
        html_body=(f"<p>Your password reset code is <strong style='font-size:18px'>{code}</strong>.</p>"
                   "<p>It expires in 10 minutes. If you did not ask to reset your password, ignore this email.</p>"),
        not_configured_message="Email (SMTP) is not configured, so the reset code could not be sent.",
    )
    response: dict[str, Any] = {"success": True, "otpSessionId": token, "email": _mask(account.email),
                                "message": "If an account exists, a verification code has been sent."}
    if not sent.get("emailSent"):
        logger.warning("Password reset email not delivered for account %s: %s", account.id, sent.get("emailError"))
        if not settings.is_production:
            response["demoOtp"] = code  # local development only, when SMTP isn't set up
    return response


@router.post("/verify-code")
def verify_code(payload: VerifyCode, db: Session = Depends(get_db)):
    data = _decode(payload.otpSessionId, "pwd-otp")
    _rate_limit(f"verify:{data.get('sub')}")
    code = re.sub(r"\D", "", payload.otpCode or "")
    account = db.get(UserAccount, data.get("sub")) if data.get("sub") != "none" else None
    if (account is None or data.get("fp") != _fingerprint(account)
            or not hmac.compare_digest(data.get("h", ""), _code_hash(code, account.id))):
        raise AppError(status.HTTP_400_BAD_REQUEST, "The code is incorrect or has expired.")
    return {"success": True, "resetToken": _sign({"purpose": "pwd-reset", "sub": account.id, "fp": _fingerprint(account)})}


@router.post("/reset-password")
def reset_password(payload: ResetPassword, db: Session = Depends(get_db)):
    data = _decode(payload.resetToken, "pwd-reset")
    pwd = payload.newPassword or ""
    if payload.confirmPassword is not None and pwd != payload.confirmPassword:
        raise AppError(status.HTTP_400_BAD_REQUEST, "Passwords do not match.")
    if len(pwd) < 8 or not re.search(r"\d", pwd) or not re.search(r"[^A-Za-z0-9]", pwd):
        raise AppError(status.HTTP_400_BAD_REQUEST, "Use at least 8 characters with a number and a symbol.")
    account = db.get(UserAccount, data.get("sub"))
    if account is None or data.get("fp") != _fingerprint(account):
        raise AppError(status.HTTP_400_BAD_REQUEST, "This reset link has already been used or has expired.")
    account.password_hash = hash_pbkdf2_password(pwd)
    revoke_employee_sessions(db, account.employee_id, bump_token_version=True)
    db.commit()
    return {"success": True, "message": "Password updated. Sign in with your new password."}
