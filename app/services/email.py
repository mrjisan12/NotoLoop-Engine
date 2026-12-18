from __future__ import annotations

import logging
import smtplib
from email.message import EmailMessage
from html import escape
from typing import Protocol

from fastapi import BackgroundTasks, HTTPException
from starlette.concurrency import run_in_threadpool

from app.core.config import settings

logger = logging.getLogger(__name__)


class EmailSender(Protocol):
    async def send(self, *, to_email: str, subject: str, text_body: str, html_body: str) -> None: ...


class SMTPEmailSender:
    """Send transactional emails via SMTP (e.g., Gmail) without blocking the event loop."""

    def _send_sync(self, *, to_email: str, subject: str, text_body: str, html_body: str) -> None:
        from_email = settings.SMTP_FROM_EMAIL.strip() or settings.SMTP_USERNAME.strip()
        if not settings.EMAIL_ENABLED or not settings.SMTP_USERNAME.strip() or not from_email:
            logger.info("Email delivery disabled or unconfigured; skipping send to %s (%s)", to_email, subject)
            return

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = f"{settings.SMTP_FROM_NAME} <{from_email}>"
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")

        password = settings.SMTP_PASSWORD.get_secret_value()
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=15) as server:
            if settings.SMTP_USE_TLS:
                server.starttls()
            if settings.SMTP_USERNAME and password:
                server.login(settings.SMTP_USERNAME, password)
            server.send_message(msg)

    async def send(self, *, to_email: str, subject: str, text_body: str, html_body: str) -> None:
        try:
            await run_in_threadpool(
                self._send_sync,
                to_email=to_email,
                subject=subject,
                text_body=text_body,
                html_body=html_body,
            )
        except (OSError, smtplib.SMTPException):
            logger.exception("SMTP email delivery failed for %s", to_email)
            raise HTTPException(
                503, "Unable to send email right now. Please try again shortly."
            ) from None


def _wrap_html(title: str, body_html: str) -> str:
    return (
        "<!doctype html><html><body style=\"font-family:Arial,sans-serif;background:#f8fafc;"
        "padding:24px;color:#0f172a;\">"
        "<div style=\"max-width:520px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;"
        "border-radius:16px;padding:28px;\">"
        f"<h2 style=\"margin:0 0 12px;color:#003366;\">{escape(title)}</h2>"
        f"{body_html}"
        "<hr style=\"border:none;border-top:1px solid #e2e8f0;margin:24px 0;\">"
        "<p style=\"margin:0;font-size:12px;color:#64748b;\">NotoLoop Academic Marketplace</p>"
        "</div></body></html>"
    )


async def send_signup_otp_email(
    sender: EmailSender, *, to_email: str, full_name: str, otp: str
) -> None:
    safe_name = escape(full_name)
    text = (
        f"Hi {full_name},\n\n"
        f"Your NotoLoop email verification code is: {otp}\n"
        f"This code expires in {settings.OTP_EXPIRE_MINUTES} minutes.\n\n"
        "If you did not request this, you can safely ignore this email."
    )
    html = _wrap_html(
        "Verify your NotoLoop email",
        f"<p>Hi {safe_name},</p>"
        "<p>Use the 6-digit verification code below to complete your NotoLoop registration:</p>"
        f"<p style=\"font-size:28px;font-weight:bold;letter-spacing:6px;color:#003366;"
        f"background:#f1f5f9;padding:14px 20px;border-radius:12px;display:inline-block;\">{escape(otp)}</p>"
        f"<p style=\"color:#475569;font-size:13px;\">This code expires in {settings.OTP_EXPIRE_MINUTES} minutes.</p>",
    )
    await sender.send(
        to_email=to_email,
        subject="Your NotoLoop Verification Code",
        text_body=text,
        html_body=html,
    )


async def send_registration_success_email(
    sender: EmailSender, *, to_email: str, full_name: str
) -> None:
    safe_name = escape(full_name)
    frontend_origin = (
        settings.CORS_ORIGINS[0] if settings.CORS_ORIGINS else "http://localhost:3000"
    ).rstrip("/")
    login_url = f"{frontend_origin}/login"
    safe_login_url = escape(login_url, quote=True)
    text = (
        f"Welcome to NotoLoop, {full_name}!\n\n"
        "Your account verification is complete. Please login to access your NotoLoop account.\n\n"
        f"Login here: {login_url}"
    )
    html = _wrap_html(
        "Account Verification Complete",
        f"<p>Hi {safe_name},</p>"
        "<p>Your account verification is complete! Please login to access your NotoLoop dashboard, browse notes, and set up your study hub.</p>"
        "<p style=\"margin:24px 0;\">"
        f"<a href=\"{safe_login_url}\" "
        "style=\"display:inline-block;padding:12px 24px;background:#003366;color:#ffffff;"
        "text-decoration:none;font-weight:bold;border-radius:10px;border:2px solid #84CC16;\">"
        "Login to NotoLoop"
        "</a>"
        "</p>"
        f"<p style=\"color:#475569;font-size:12px;\">Or copy this link into your browser: {safe_login_url}</p>",
    )
    await sender.send(
        to_email=to_email,
        subject="Welcome to NotoLoop — Account Verification Complete",
        text_body=text,
        html_body=html,
    )


async def send_password_reset_otp_email(
    sender: EmailSender, *, to_email: str, full_name: str, otp: str
) -> None:
    safe_name = escape(full_name)
    text = (
        f"Hi {full_name},\n\n"
        f"Your NotoLoop password reset code is: {otp}\n"
        f"This code expires in {settings.OTP_EXPIRE_MINUTES} minutes.\n\n"
        "If you did not request a password reset, please ignore this email."
    )
    html = _wrap_html(
        "Reset your NotoLoop password",
        f"<p>Hi {safe_name},</p>"
        "<p>Use the 6-digit code below to reset your NotoLoop password:</p>"
        f"<p style=\"font-size:28px;font-weight:bold;letter-spacing:6px;color:#003366;"
        f"background:#f1f5f9;padding:14px 20px;border-radius:12px;display:inline-block;\">{escape(otp)}</p>"
        f"<p style=\"color:#475569;font-size:13px;\">This code expires in {settings.OTP_EXPIRE_MINUTES} minutes.</p>",
    )
    await sender.send(
        to_email=to_email,
        subject="NotoLoop Password Reset Code",
        text_body=text,
        html_body=html,
    )


async def send_profile_approved_email(
    sender: EmailSender, *, to_email: str, full_name: str, store_name: str | None = None
) -> None:
    safe_name = escape(full_name)
    store_line = (
        f"Your store ({store_name}) is now live and publicly visible."
        if store_name
        else "Your student profile and store are now approved and publicly visible."
    )
    safe_store_line = escape(store_line)
    text = (
        f"Congratulations {full_name}!\n\n"
        "Your NotoLoop profile has reached 100% completion and has been verified and approved.\n"
        f"{store_line}\n\n"
        "You can now sign in and manage your store and resources on NotoLoop."
    )
    html = _wrap_html(
        "Your NotoLoop profile is approved!",
        f"<p>Congratulations {safe_name},</p>"
        "<p>Your NotoLoop student profile has reached 100% completion and has been verified and approved.</p>"
        f"<p><strong>{safe_store_line}</strong></p>"
        "<p>You can now sign in and manage your store and study resources.</p>",
    )
    await sender.send(
        to_email=to_email,
        subject="Your NotoLoop Profile Has Been Approved",
        text_body=text,
        html_body=html,
    )


async def send_profile_rejected_email(
    sender: EmailSender, *, to_email: str, full_name: str, reason: str | None = None
) -> None:
    safe_name = escape(full_name)
    reason_text = reason.strip() if reason and reason.strip() else "Please review your profile details and update any missing or inaccurate information."
    safe_reason = escape(reason_text)
    text = (
        f"Hi {full_name},\n\n"
        "Your NotoLoop profile review requires updates before it can be approved.\n"
        f"Feedback: {reason_text}\n\n"
        "Sign in to update your profile and resubmit for approval."
    )
    html = _wrap_html(
        "Action needed on your NotoLoop profile",
        f"<p>Hi {safe_name},</p>"
        "<p>Your NotoLoop profile review requires updates before it can be approved.</p>"
        f"<p style=\"background:#fffbeb;border:1px solid #fde68a;padding:12px 16px;border-radius:10px;\">"
        f"<strong>Reviewer note:</strong> {safe_reason}</p>"
        "<p>Please sign in to update your profile details.</p>",
    )
    await sender.send(
        to_email=to_email,
        subject="Action Required: NotoLoop Profile Review",
        text_body=text,
        html_body=html,
    )


async def send_store_inquiry_email(
    sender: EmailSender,
    *,
    to_email: str,
    store_name: str,
    sender_name: str,
    sender_email: str,
    subject_line: str,
    message_body: str,
) -> None:
    safe_store = escape(store_name)
    safe_sender = escape(sender_name)
    safe_sender_email = escape(sender_email)
    safe_subject = escape(subject_line)
    safe_body = escape(message_body).replace("\n", "<br>")
    text = (
        f"Hi {store_name},\n\n"
        f"You received a new inquiry from {sender_name} ({sender_email}):\n"
        f"Subject: {subject_line}\n\n"
        f"{message_body}\n"
    )
    html = _wrap_html(
        f"New inquiry for {store_name}",
        f"<p>You received a new message for <strong>{safe_store}</strong>:</p>"
        f"<p><strong>From:</strong> {safe_sender} ({safe_sender_email})<br>"
        f"<strong>Subject:</strong> {safe_subject}</p>"
        f"<div style=\"background:#f8fafc;border:1px solid #e2e8f0;padding:12px 16px;"
        f"border-radius:10px;\">{safe_body}</div>",
    )
    await sender.send(
        to_email=to_email,
        subject=f"[NotoLoop Store Inquiry] {subject_line}",
        text_body=text,
        html_body=html,
    )


async def send_payment_invoice_email(
    sender: EmailSender,
    *,
    to_email: str,
    full_name: str,
    invoice_number: str,
    eps_transaction_id: str | None,
    resource_title: str,
    course_code: str | None,
    amount_bdt: int,
    payment_method: str,
    paid_at_str: str,
) -> None:
    safe_name = escape(full_name)
    safe_invoice = escape(invoice_number)
    safe_eps_tx = escape(eps_transaction_id or "—")
    safe_title = escape(resource_title)
    safe_course = escape(course_code or "Academic Resource")
    safe_method = escape(payment_method)
    safe_paid_at = escape(paid_at_str)
    frontend_origin = (
        settings.CORS_ORIGINS[0] if settings.CORS_ORIGINS else "http://localhost:3000"
    ).rstrip("/")
    library_url = f"{frontend_origin}/account/my-purchases"
    safe_library_url = escape(library_url, quote=True)

    text = (
        f"Hi {full_name},\n\n"
        f"Thank you for your purchase on NotoLoop!\n\n"
        f"Payment Invoice\n"
        f"Invoice / Reference: {invoice_number}\n"
        f"EPS Transaction ID: {eps_transaction_id or 'N/A'}\n"
        f"Date: {paid_at_str}\n"
        f"Payment Method: {payment_method}\n"
        f"Resource: {resource_title} ({course_code or 'Academic Resource'})\n"
        f"Total Paid: BDT {amount_bdt}\n"
        f"Status: Confirmed\n\n"
        f"Open your purchased notes here: {library_url}\n"
    )

    body_html = (
        "<div style=\"background:linear-gradient(135deg,#003366 0%,#0b4a8a 100%);"
        "border-radius:14px;padding:18px 20px;margin-bottom:20px;color:#ffffff;\">"
        "<table style=\"width:100%;border-collapse:collapse;\"><tr>"
        "<td style=\"vertical-align:middle;\">"
        "<span style=\"font-size:18px;font-weight:800;letter-spacing:-0.02em;\">notoloop</span>"
        "<div style=\"font-size:11px;color:#cbd5e1;margin-top:2px;\">Academic Resource Marketplace</div>"
        "</td>"
        "<td style=\"text-align:right;vertical-align:middle;\">"
        "<span style=\"display:inline-block;background:#84CC16;color:#003366;font-size:11px;"
        "font-weight:800;padding:5px 12px;border-radius:999px;text-transform:uppercase;\">"
        "Payment Invoice</span>"
        "</td>"
        "</tr></table>"
        "</div>"
        f"<p style=\"margin:0 0 12px;\">Hi <strong>{safe_name}</strong>,</p>"
        "<p style=\"margin:0 0 18px;color:#334155;\">"
        "Your payment has been confirmed and your resource is now unlocked in your library.</p>"
        "<div style=\"background:#f8fafc;border:1px solid #e2e8f0;border-radius:12px;"
        "padding:16px;margin-bottom:18px;\">"
        "<table style=\"width:100%;border-collapse:collapse;font-size:13px;\">"
        f"<tr><td style=\"padding:5px 0;color:#64748b;\">Invoice / Ref</td>"
        f"<td style=\"padding:5px 0;text-align:right;font-weight:700;color:#0f172a;\">{safe_invoice}</td></tr>"
        f"<tr><td style=\"padding:5px 0;color:#64748b;\">Gateway Tx ID</td>"
        f"<td style=\"padding:5px 0;text-align:right;font-weight:600;color:#0f172a;\">{safe_eps_tx}</td></tr>"
        f"<tr><td style=\"padding:5px 0;color:#64748b;\">Date</td>"
        f"<td style=\"padding:5px 0;text-align:right;color:#0f172a;\">{safe_paid_at}</td></tr>"
        f"<tr><td style=\"padding:5px 0;color:#64748b;\">Payment Method</td>"
        f"<td style=\"padding:5px 0;text-align:right;font-weight:600;color:#003366;\">{safe_method}</td></tr>"
        f"<tr><td style=\"padding:5px 0;color:#64748b;\">Status</td>"
        "<td style=\"padding:5px 0;text-align:right;\">"
        "<span style=\"display:inline-block;background:#dcfce7;color:#166534;font-size:11px;"
        "font-weight:700;padding:2px 8px;border-radius:999px;\">Confirmed</span>"
        "</td></tr>"
        "</table>"
        "</div>"
        "<div style=\"border:1px solid #e2e8f0;border-radius:12px;overflow:hidden;margin-bottom:20px;\">"
        "<div style=\"background:#f1f5f9;padding:10px 16px;font-size:11px;font-weight:700;"
        "text-transform:uppercase;color:#475569;letter-spacing:0.04em;\">Itemized Summary</div>"
        "<table style=\"width:100%;border-collapse:collapse;font-size:13px;\">"
        "<tr>"
        f"<td style=\"padding:12px 16px;\"><strong style=\"color:#003366;\">{safe_title}</strong>"
        f"<div style=\"font-size:11px;color:#64748b;margin-top:2px;\">{safe_course}</div></td>"
        f"<td style=\"padding:12px 16px;text-align:right;font-weight:800;color:#0f172a;white-space:nowrap;\">"
        f"BDT {amount_bdt}</td>"
        "</tr>"
        "<tr style=\"border-top:1px solid #e2e8f0;background:#f8fafc;\">"
        "<td style=\"padding:10px 16px;font-weight:700;color:#0f172a;\">Total Paid</td>"
        f"<td style=\"padding:10px 16px;text-align:right;font-weight:800;font-size:15px;color:#003366;\">"
        f"BDT {amount_bdt}</td>"
        "</tr>"
        "</table>"
        "</div>"
        "<p style=\"margin:22px 0 8px;text-align:center;\">"
        f"<a href=\"{safe_library_url}\" "
        "style=\"display:inline-block;padding:12px 26px;background:#003366;color:#ffffff;"
        "text-decoration:none;font-weight:700;border-radius:10px;border:2px solid #84CC16;\">"
        "Open My Purchased Resources"
        "</a>"
        "</p>"
    )

    html = _wrap_html("Payment Confirmation & Invoice", body_html)
    await sender.send(
        to_email=to_email,
        subject=f"NotoLoop Payment Invoice — {resource_title} ({invoice_number})",
        text_body=text,
        html_body=html,
    )


async def dispatch_email(
    background_tasks: BackgroundTasks | None,
    coro_fn,
    *args,
    **kwargs,
) -> None:
    """Queue an email task in FastAPI BackgroundTasks when available, else await inline."""
    if background_tasks is not None:
        background_tasks.add_task(coro_fn, *args, **kwargs)
    else:
        await coro_fn(*args, **kwargs)
