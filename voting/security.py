"""
Authentication helpers: OTP generation/verification and login-failure throttling.
"""
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone

log = logging.getLogger("voting.security")


# ------------------------------------------------------------------ OTP

def generate_otp():
    """Cryptographically secure 6-digit code (000000-999999).
    If DEMO_FIXED_OTP is set (demonstrations only), that fixed code is used instead."""
    if getattr(settings, "DEMO_FIXED_OTP", ""):
        return settings.DEMO_FIXED_OTP
    return f"{secrets.randbelow(1_000_000):06d}"


def issue_otp(user):
    """Create a new OTP, store only its hash + expiry, e-mail the plain code. Returns the plain code."""
    code = generate_otp()
    now = timezone.now()
    user.otp_hash = make_password(code)  # hashed with bcrypt, like the password
    user.otp_expires_at = now + timedelta(minutes=settings.OTP_VALID_MINUTES)
    user.otp_attempts = 0
    user.otp_sent_at = now
    user.save(update_fields=["otp_hash", "otp_expires_at", "otp_attempts", "otp_sent_at"])

    send_mail(
        subject=f"{settings.SITE_NAME}: your login code",
        message=(
            f"Hello {user.full_name},\n\n"
            f"Your one-time login code is: {code}\n\n"
            f"It expires in {settings.OTP_VALID_MINUTES} minutes and can only be used once.\n"
            "If you did not try to log in, please contact the election administrator.\n"
        ),
        from_email=settings.DEFAULT_FROM_EMAIL,
        recipient_list=[user.email],
        fail_silently=False,
    )
    log.info("OTP issued for %s", user.voter_code)
    return code


class OTPResult:
    OK = "ok"
    EXPIRED = "expired"
    INVALID = "invalid"
    TOO_MANY = "too_many"
    NONE = "none"


def verify_otp(user, code):
    """Check a submitted OTP. The OTP is cleared on success so it cannot be reused."""
    if not user.otp_hash or not user.otp_expires_at:
        return OTPResult.NONE
    if timezone.now() > user.otp_expires_at:
        clear_otp(user)
        return OTPResult.EXPIRED
    if user.otp_attempts >= settings.OTP_MAX_ATTEMPTS:
        clear_otp(user)
        return OTPResult.TOO_MANY

    code = (code or "").strip()
    if len(code) == 6 and code.isdigit() and check_password(code, user.otp_hash):
        clear_otp(user)
        return OTPResult.OK

    user.otp_attempts += 1
    user.save(update_fields=["otp_attempts"])
    log.warning("Wrong OTP for %s (attempt %s)", user.voter_code, user.otp_attempts)
    if user.otp_attempts >= settings.OTP_MAX_ATTEMPTS:
        clear_otp(user)
        return OTPResult.TOO_MANY
    return OTPResult.INVALID


def clear_otp(user):
    user.otp_hash = None
    user.otp_expires_at = None
    user.otp_attempts = 0
    user.save(update_fields=["otp_hash", "otp_expires_at", "otp_attempts"])


def resend_wait_seconds(user):
    """Seconds left before another OTP may be sent (0 = can send now)."""
    if not user.otp_sent_at:
        return 0
    elapsed = (timezone.now() - user.otp_sent_at).total_seconds()
    return max(0, int(settings.OTP_RESEND_SECONDS - elapsed))


# ------------------------------------------------------------------ Login throttling

def _key(voter_code):
    return f"login-fail:{(voter_code or '').strip().upper()}"


def is_locked_out(voter_code):
    return cache.get(_key(voter_code), 0) >= settings.LOGIN_MAX_FAILURES


def register_failure(voter_code):
    key = _key(voter_code)
    count = cache.get(key, 0) + 1
    cache.set(key, count, timeout=settings.LOGIN_LOCKOUT_MINUTES * 60)
    log.warning("Failed login for %s (%s)", voter_code, count)
    return count


def reset_failures(voter_code):
    cache.delete(_key(voter_code))
