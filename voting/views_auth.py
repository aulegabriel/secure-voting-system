"""
Two-step authentication (Section 3.5.1, item 1):
  Step 1 — Voter ID + password (bcrypt hash check)
  Step 2 — 6-digit OTP e-mailed to the voter, valid for 5 minutes
Only after step 2 is a real Django session started (login() also rotates the session id).
"""
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods, require_POST

from . import security
from .forms import LoginForm, OTPForm
from .models import User

PENDING_KEY = "pending_2fa_user"


def home_for(user):
    return reverse("panel:dashboard") if user.is_admin else reverse("voter:dashboard")


def _pending_user(request):
    uid = request.session.get(PENDING_KEY)
    if not uid:
        return None
    try:
        return User.objects.get(pk=uid, is_active=True)
    except User.DoesNotExist:
        return None


def _send_otp(request, user):
    try:
        code = security.issue_otp(user)
    except Exception:  # SMTP failure etc.
        security.log.exception("Could not send OTP e-mail to %s", user.voter_code)
        messages.error(request, "We could not send your login code. Please try again shortly.")
        return False
    if settings.DEMO_SHOW_OTP or settings.DEMO_FIXED_OTP:
        request.session["demo_otp"] = code
    return True


@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.user.is_authenticated:
        return redirect(home_for(request.user))

    form = LoginForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        code = form.cleaned_data["voter_code"].strip().upper()
        if security.is_locked_out(code):
            messages.error(request, f"Too many failed attempts. Try again in {settings.LOGIN_LOCKOUT_MINUTES} minutes.")
            return render(request, "auth/login.html", {"form": LoginForm()})

        user = authenticate(request, voter_code=code, password=form.cleaned_data["password"])
        if user is None:
            security.register_failure(code)
            # Same message whether the ID or the password is wrong (no account enumeration)
            messages.error(request, "Invalid Voter ID or password, or your account is not accredited.")
            return render(request, "auth/login.html", {"form": LoginForm(initial={"voter_code": code})})

        security.reset_failures(code)
        request.session.cycle_key()
        request.session[PENDING_KEY] = user.pk
        request.session.pop("demo_otp", None)
        if _send_otp(request, user):
            messages.info(request, f"A 6-digit code has been sent to {mask_email(user.email)}.")
        return redirect("verify_otp")

    return render(request, "auth/login.html", {"form": form})


@require_http_methods(["GET", "POST"])
def verify_otp_view(request):
    user = _pending_user(request)
    if user is None:
        messages.warning(request, "Please log in first.")
        return redirect("login")

    form = OTPForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        result = security.verify_otp(user, form.cleaned_data["otp"])
        if result == security.OTPResult.OK:
            request.session.pop(PENDING_KEY, None)
            request.session.pop("demo_otp", None)
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")  # rotates session id
            messages.success(request, f"Welcome, {user.full_name}.")
            return redirect(home_for(user))
        if result == security.OTPResult.INVALID:
            left = settings.OTP_MAX_ATTEMPTS - user.otp_attempts
            messages.error(request, f"Incorrect code. {left} attempt(s) left.")
        elif result == security.OTPResult.EXPIRED:
            messages.error(request, "That code has expired. Request a new one.")
        elif result == security.OTPResult.TOO_MANY:
            messages.error(request, "Too many wrong codes. Request a new one.")
        else:
            messages.error(request, "No active code. Request a new one.")
        form = OTPForm()

    ctx = {
        "form": form,
        "email": mask_email(user.email),
        "minutes": settings.OTP_VALID_MINUTES,
        "expires_at": user.otp_expires_at,
        "resend_wait": security.resend_wait_seconds(user),
        "demo_otp": request.session.get("demo_otp") if (settings.DEMO_SHOW_OTP or settings.DEMO_FIXED_OTP) else None,
        "demo_fixed": bool(settings.DEMO_FIXED_OTP),
    }
    return render(request, "auth/verify_otp.html", ctx)


@require_POST
def resend_otp_view(request):
    user = _pending_user(request)
    if user is None:
        return redirect("login")
    wait = security.resend_wait_seconds(user)
    if wait:
        messages.warning(request, f"Please wait {wait} seconds before requesting another code.")
    elif _send_otp(request, user):
        messages.info(request, f"A new code has been sent to {mask_email(user.email)}.")
    return redirect("verify_otp")


@require_POST
def logout_view(request):
    logout(request)  # flushes the session completely
    messages.info(request, "You have been logged out.")
    return redirect("login")


def mask_email(email):
    name, _, domain = email.partition("@")
    if len(name) <= 2:
        return f"{name[0]}***@{domain}"
    return f"{name[:2]}{'*' * (len(name) - 2)}@{domain}"
