"""Minimal mail helper.

Without MAIL_SERVER, messages go to a private development outbox instead of SMTP:
an in-memory list (app.extensions["dev_outbox"]) under TESTING, otherwise one .txt
file per message in instance/dev_mail/. The log only says that a message was saved,
never its body, link or code.

The outbox is only used when TESTING is on or SECURESHOP_ENV is development/test.
In any other environment without MAIL_SERVER the message is dropped and an error with
the masked recipient is logged (RT-S20). instance/dev_mail/ is gitignored, demo-only
and can be deleted at any time.
"""
import os
import secrets
import smtplib
from datetime import datetime, timezone
from email.message import EmailMessage

from flask import current_app

# SECURESHOP_ENV values in which the file outbox (instance/dev_mail/) may be used.
DEV_OUTBOX_ENVS = frozenset({"development", "test"})

def _mask_email(address):
    """'jane@example.com' -> 'j***@example.com' (safe to put in a log line)."""
    local, sep, domain = (address or "").partition("@")
    if not sep:
        return "***"
    return f"{local[:1]}***@{domain}"


def _save_dev_mail(to, subject, body):
    app = current_app._get_current_object()
    if app.config.get("TESTING"):
        app.extensions.setdefault("dev_outbox", []).append(
            {"to": to, "subject": subject, "body": body}
        )
        return
    folder = os.path.join(app.instance_path, "dev_mail")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    path = os.path.join(folder, f"{stamp}-{secrets.token_hex(4)}.txt")
    with open(path, "x", encoding="utf-8") as fh:
        fh.write(f"To: {to}\nSubject: {subject}\n\n{body}\n")


def dev_outbox_allowed(app):
    """The dev outbox may only be used in tests or an explicit development/test environment (RT-S20)."""
    return bool(app.config.get("TESTING")) or app.config.get("SECURESHOP_ENV") in DEV_OUTBOX_ENVS


def send_email(to, subject, body):
    """Return True only if a message was really handed to an SMTP server."""
    cfg = current_app.config
    if cfg.get("MAIL_DEV_LOG_ONLY") or not cfg.get("MAIL_SERVER"):
        if not dev_outbox_allowed(current_app):
            # Any other environment without SMTP settings: never write the message
            # (it contains confirmation/reset links) to disk. Callers already show the
            # same generic message whether or not mail went out, so nothing leaks.
            current_app.logger.error(
                "[MAIL] not sent to %s: no mail server configured outside development/test",
                _mask_email(to),
            )
            return False
        _save_dev_mail(to, subject, body)
        current_app.logger.info("[DEV MAIL] saved for %s", _mask_email(to))
        return False
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["MAIL_DEFAULT_SENDER"], to, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(cfg["MAIL_SERVER"], cfg["MAIL_PORT"], timeout=10) as smtp:
            if cfg.get("MAIL_USE_TLS"):
                smtp.starttls()
            if cfg.get("MAIL_USERNAME"):
                smtp.login(cfg["MAIL_USERNAME"], cfg["MAIL_PASSWORD"])
            smtp.send_message(msg)
    except Exception:
        current_app.logger.exception("Failed to send email")
        return False
    return True


def send_confirmation_email(user, link):
    return send_email(
        user.email,
        "Confirm your SecureShop account",
        f"Hello {user.name},\n\nConfirm your account: {link}\n\nIf you did not register, ignore this email.",
    )


def send_password_reset_email(user, link):
    return send_email(
        user.email,
        "Reset your SecureShop password",
        f"Hello {user.name},\n\nReset your password (link valid for 30 minutes, single use): {link}\n\n"
        "If you did not ask for this, ignore this email; your password will not change.",
    )
