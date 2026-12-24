"""Email delivery helper supporting HTTPS APIs (Render Free compatible) and SMTP."""

import html
import smtplib
import ssl
from email.message import EmailMessage
import requests
from config import Config


def get_email_provider_status():
    """Return (is_configured: bool, provider_label: str) without exposing secrets."""
    if Config.BREVO_API_KEY and Config.MAIL_FROM:
        return True, "Brevo API (HTTPS)"
    if Config.RESEND_API_KEY and Config.MAIL_FROM:
        return True, "Resend API (HTTPS)"
    if Config.SMTP_HOST and Config.SMTP_USER and Config.SMTP_PASSWORD and Config.MAIL_FROM:
        return True, f"SMTP ({Config.SMTP_HOST})"
    return False, "Not configured"


def _send_via_brevo(to_email, subject, html_body, text_body):
    """Send transactional email over HTTPS (port 443) via Brevo REST API."""
    response = requests.post(
        "https://api.brevo.com/v3/smtp/email",
        headers={
            "api-key": Config.BREVO_API_KEY,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        json={
            "sender": {
                "name": Config.MAIL_FROM_NAME,
                "email": Config.MAIL_FROM,
            },
            "to": [{"email": to_email}],
            "subject": subject,
            "htmlContent": html_body,
            "textContent": text_body,
        },
        timeout=15,
    )
    if response.status_code in (200, 201, 202):
        return True, "Email sent."
    try:
        err_msg = response.json().get("message") or response.text[:160]
    except Exception:
        err_msg = response.text[:160]
    return False, f"Brevo email failed ({response.status_code}): {err_msg}"


def _send_via_resend(to_email, subject, html_body, text_body):
    """Send transactional email over HTTPS (port 443) via Resend REST API."""
    response = requests.post(
        "https://api.resend.com/emails",
        headers={
            "Authorization": f"Bearer {Config.RESEND_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "from": f"{Config.MAIL_FROM_NAME} <{Config.MAIL_FROM}>",
            "to": [to_email],
            "subject": subject,
            "html": html_body,
            "text": text_body,
        },
        timeout=15,
    )
    if response.status_code in (200, 201, 202):
        return True, "Email sent."
    try:
        err_msg = response.json().get("message") or response.text[:160]
    except Exception:
        err_msg = response.text[:160]
    return False, f"Resend email failed ({response.status_code}): {err_msg}"


def _send_via_smtp(to_email, subject, html_body, text_body):
    """Send email via standard SMTP (works locally or on hosts allowing SMTP ports)."""
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"{Config.MAIL_FROM_NAME} <{Config.MAIL_FROM}>"
    msg["To"] = to_email
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    if Config.SMTP_PORT == 465:
        context = ssl.create_default_context()
        with smtplib.SMTP_SSL(Config.SMTP_HOST, Config.SMTP_PORT, context=context, timeout=15) as server:
            server.login(Config.SMTP_USER, Config.SMTP_PASSWORD)
            server.send_message(msg)
    else:
        with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT, timeout=15) as server:
            server.ehlo()
            if Config.SMTP_USE_TLS:
                context = ssl.create_default_context()
                server.starttls(context=context)
                server.ehlo()
            server.login(Config.SMTP_USER, Config.SMTP_PASSWORD)
            server.send_message(msg)
    return True, "Email sent."


def send_password_reset_email(to_email, user_name, otp_code, expires_minutes=10):
    """
    Send a branded 6-digit password reset verification email.

    Returns:
        tuple[bool, str]: (success, status_or_error_message)
    """
    subject = f"{otp_code} is your DocIntel AI password reset code"

    text_body = (
        f"Hello {user_name},\n\n"
        f"We received a request to reset your Document Intelligence Assistant password.\n\n"
        f"Your 6-digit verification code is: {otp_code}\n\n"
        f"This code expires in {expires_minutes} minutes.\n"
        f"If you did not request a password reset, you can safely ignore this email.\n\n"
        f"— DocIntel AI Security Team"
    )

    safe_name = html.escape(user_name or "User")
    html_body = f"""
    <div style="font-family: 'Segoe UI', Arial, sans-serif; background:#f4f7fb; padding:28px 16px;">
      <div style="max-width:480px; margin:0 auto; background:#ffffff; border:1px solid #e2e8f0; border-radius:16px; overflow:hidden;">
        <div style="background:linear-gradient(135deg,#1d4ed8,#3b82f6); padding:22px 26px; color:#ffffff;">
          <h2 style="margin:0; font-size:20px; font-weight:700;">DocIntel AI</h2>
          <p style="margin:4px 0 0; font-size:13px; opacity:0.9;">Password Reset Verification</p>
        </div>
        <div style="padding:26px; color:#0f172a;">
          <p style="margin:0 0 12px; font-size:15px;">Hi <strong>{safe_name}</strong>,</p>
          <p style="margin:0 0 18px; font-size:14px; color:#475569; line-height:1.5;">
            Use the 6-digit verification code below to reset your Document Intelligence Assistant password:
          </p>
          <div style="text-align:center; margin:20px 0; padding:16px; background:#eff6ff; border:1px solid #bfdbfe; border-radius:12px;">
            <span style="font-size:32px; font-weight:800; letter-spacing:8px; color:#1d4ed8;">{otp_code}</span>
          </div>
          <p style="margin:0 0 10px; font-size:13px; color:#64748b;">
            This code expires in <strong>{expires_minutes} minutes</strong> and can only be used once.
          </p>
          <p style="margin:0; font-size:13px; color:#94a3b8;">
            Didn't request this? You can safely ignore this email—your account remains secure.
          </p>
        </div>
      </div>
    </div>
    """

    configured, _label = get_email_provider_status()
    if not configured:
        return (
            False,
            "Email service is not configured yet. Please set BREVO_API_KEY + MAIL_FROM (recommended for Render Free) or SMTP settings in your environment variables.",
        )

    try:
        if Config.BREVO_API_KEY and Config.MAIL_FROM:
            return _send_via_brevo(to_email, subject, html_body, text_body)
        if Config.RESEND_API_KEY and Config.MAIL_FROM:
            return _send_via_resend(to_email, subject, html_body, text_body)
        return _send_via_smtp(to_email, subject, html_body, text_body)
    except requests.RequestException:
        return False, "Could not reach the email service right now. Please try again in a moment."
    except smtplib.SMTPAuthenticationError:
        return False, "Email authentication failed. Please check SMTP_USER and SMTP_PASSWORD."
    except Exception:
        return False, "Failed to send verification email. Please verify your email configuration and try again."
