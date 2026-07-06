"""
notifications.py — SMS (SendPK) + Email (Resend) notification service for SmileCare Dental.

All functions are async and never raise — failures are logged and
False/None is returned so the agent pipeline is never interrupted.

Functions:
    send_sms(phone, message)                          → bool
    send_email(to, subject, html)                     → bool
    send_booking_confirmation(patient, appointment)   → None
    send_cancellation_notice(patient, appointment)    → None
    send_reminder(patient, appointment, hours_before) → None
"""

from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime

import httpx
import resend

from config import settings

logger = logging.getLogger(__name__)


# ── Internal helpers ───────────────────────────────────────────────────────

def _format_phone_pk(phone: str) -> str:
    """
    Strip non-digit characters and convert to Pakistani international format.

    Examples:
        "0300-1234567"   → "923001234567"
        "0300 1234567"   → "923001234567"
        "03001234567"    → "923001234567"
        "923001234567"   → "923001234567"   (already formatted, no change)
    """
    digits = re.sub(r"\D", "", phone)
    if digits.startswith("0"):
        digits = "92" + digits[1:]
    return digits


def _fmt_dt(dt: datetime) -> tuple[str, str, str]:
    """
    Return human-readable (day_abbr, date_str, time_str).

    Example: ("Thu", "10 Jul", "10:30 AM")
    """
    day = dt.strftime("%a")
    date = f"{dt.day} {dt.strftime('%b')}"
    # lstrip("0") removes leading zero from hour e.g. "09:00 AM" → "9:00 AM"
    time = dt.strftime("%I:%M %p").lstrip("0")
    return day, date, time


def _build_email_html(
    patient: dict,
    appointment: dict,
    title: str,
    intro: str,
) -> str:
    """
    Build a clean, inline-CSS, mobile-friendly HTML email.

    Layout:
        - Green header (#1D9E75) with clinic name
        - White card body with appointment detail table
        - Muted footer with 24h-notice reminder
    """
    day, date, time = _fmt_dt(appointment["slot_start"])
    name     = patient.get("name", "Patient")
    service  = appointment.get("service", "")
    dentist  = appointment.get("dentist", "")
    location = appointment.get("location", "SmileCare Dental Clinic")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{title}</title>
</head>
<body style="margin:0;padding:0;background:#f0f4f3;font-family:Arial,Helvetica,sans-serif;">
  <table width="100%" cellpadding="0" cellspacing="0" role="presentation"
         style="background:#f0f4f3;padding:32px 16px;">
    <tr><td align="center">
      <table width="600" cellpadding="0" cellspacing="0" role="presentation"
             style="max-width:600px;width:100%;">

        <!-- Header -->
        <tr>
          <td style="background:#1D9E75;padding:28px 32px;
                     border-radius:10px 10px 0 0;text-align:left;">
            <p style="margin:0;color:#ffffff;font-size:22px;
                      font-weight:700;letter-spacing:0.3px;">
              SmileCare Dental
            </p>
            <p style="margin:6px 0 0;color:#c6f2e4;font-size:13px;">{title}</p>
          </td>
        </tr>

        <!-- Body -->
        <tr>
          <td style="background:#ffffff;padding:32px;
                     border-radius:0 0 10px 10px;">
            <p style="margin:0 0 8px;color:#222;font-size:16px;">
              Dear <strong>{name}</strong>,
            </p>
            <p style="margin:0 0 24px;color:#555;font-size:15px;line-height:1.65;">
              {intro}
            </p>

            <!-- Appointment detail box -->
            <table width="100%" cellpadding="0" cellspacing="4" role="presentation"
                   style="background:#f6fdf9;border:1px solid #cceedd;
                          border-radius:8px;margin-bottom:28px;">
              <tr><td style="padding:20px 24px;">
                <table width="100%" cellpadding="0" cellspacing="4" role="presentation">
                  <tr>
                    <td style="color:#888;font-size:12px;text-transform:uppercase;
                               letter-spacing:0.6px;width:130px;padding:6px 0;">Service</td>
                    <td style="color:#111;font-size:14px;font-weight:600;padding:6px 0;">{service}</td>
                  </tr>
                  <tr>
                    <td style="color:#888;font-size:12px;text-transform:uppercase;
                               letter-spacing:0.6px;padding:6px 0;">Date &amp; Time</td>
                    <td style="color:#111;font-size:14px;font-weight:600;padding:6px 0;">{day}, {date} at {time}</td>
                  </tr>
                  <tr>
                    <td style="color:#888;font-size:12px;text-transform:uppercase;
                               letter-spacing:0.6px;padding:6px 0;">Dentist</td>
                    <td style="color:#111;font-size:14px;font-weight:600;padding:6px 0;">{dentist}</td>
                  </tr>
                  <tr>
                    <td style="color:#888;font-size:12px;text-transform:uppercase;
                               letter-spacing:0.6px;padding:6px 0;">Location</td>
                    <td style="color:#444;font-size:14px;padding:6px 0;">{location}</td>
                  </tr>
                </table>
              </td></tr>
            </table>

            <!-- Footer note -->
            <p style="margin:0;color:#999;font-size:13px;line-height:1.6;
                      border-top:1px solid #eee;padding-top:20px;">
              To reschedule or cancel, please call us at least
              <strong>24 hours</strong> before your appointment.
            </p>
          </td>
        </tr>

        <!-- Caption -->
        <tr>
          <td style="padding:16px;text-align:center;">
            <p style="margin:0;color:#b0b0b0;font-size:12px;">
              SmileCare Dental Clinic &nbsp;|&nbsp; This is an automated message.
            </p>
          </td>
        </tr>

      </table>
    </td></tr>
  </table>
</body>
</html>"""


# ── Core transport functions ───────────────────────────────────────────────

async def send_sms(phone: str, message: str) -> bool:
    """
    Send an SMS via the SendPK HTTP GET API.

    Phone formatting is handled internally — pass any Pakistani format.
    Credentials are never logged.

    Returns:
        True  if SendPK responds with "OK" in response body.
        False on any failure (network, auth, API error).
    """
    username = settings.sendpk_username
    password = settings.sendpk_password

    if not username or not password:
        logger.warning("SMS skipped: SENDPK_USERNAME or SENDPK_PASSWORD not set in .env")
        return False

    formatted = _format_phone_pk(phone)

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://sendpk.com/api/sms.php",
                params={
                    "username": username,
                    "password": password,
                    "sender":   "SmileCare",
                    "mobile":   formatted,
                    "message":  message,
                },
            )
            if "OK" in resp.text:
                logger.info("SMS sent to %s****", formatted[:6])
                return True
            logger.error("SMS failed (non-OK response) to %s****: %s", formatted[:6], resp.text)
            return False

    except httpx.TimeoutException:
        logger.error("SMS timed out for %s****", formatted[:6])
        return False
    except Exception as exc:  # noqa: BLE001
        logger.error("SMS network error for %s****: %s", formatted[:6], exc)
        return False


async def send_email(to: str, subject: str, html: str) -> bool:
    """
    Send an email via the Resend Python SDK.

    Always sends from: SmileCare Dental <noreply@smilecare.pk>

    Returns:
        True  on successful send.
        False on any failure.
    """
    api_key = settings.resend_api_key

    if not api_key:
        logger.warning("Email skipped: RESEND_API_KEY not set in .env")
        return False

    try:
        resend.api_key = api_key
        params: resend.Emails.SendParams = {
            "from":    settings.resend_from_email,
            "to":      [to],
            "subject": subject,
            "html":    html,
        }
        # Resend SDK is sync — offload to thread pool to avoid blocking the event loop
        await asyncio.to_thread(resend.Emails.send, params)
        logger.info("Email sent to %s", to)
        return True

    except Exception as exc:  # noqa: BLE001
        logger.error("Email failed to %s: %s", to, exc)
        return False


# ── High-level notification functions ──────────────────────────────────────

async def send_booking_confirmation(patient: dict, appointment: dict) -> None:
    """
    Send SMS + email confirmation immediately after a booking is made.

    patient dict:
        {"id": uuid, "name": str, "phone": str, "email": str | None}

    appointment dict:
        {"id": uuid, "service": str, "slot_start": datetime,
         "dentist": str, "location": str}
    """
    day, date, time = _fmt_dt(appointment["slot_start"])
    service = appointment.get("service", "appointment")
    dentist = appointment.get("dentist", "your dentist")

    sms = (
        f"SmileCare Dental: Confirmed! {service} on {day} {date} "
        f"at {time} with {dentist}. "
        f"Reply CANCEL to cancel (24h notice required)."
    )
    await send_sms(patient["phone"], sms)

    if patient.get("email"):
        html = _build_email_html(
            patient, appointment,
            title="Appointment Confirmed",
            intro="Your appointment has been successfully booked. Here are your details:",
        )
        await send_email(
            to=patient["email"],
            subject="Appointment Confirmed — SmileCare Dental",
            html=html,
        )


async def send_cancellation_notice(patient: dict, appointment: dict) -> None:
    """
    Send SMS + email notice after an appointment is cancelled.

    Same dict shapes as send_booking_confirmation.
    """
    day, date, time = _fmt_dt(appointment["slot_start"])
    service = appointment.get("service", "appointment")

    sms = (
        f"SmileCare Dental: Your {service} on {day} {date} at {time} "
        f"has been cancelled. To rebook call us or visit our website."
    )
    await send_sms(patient["phone"], sms)

    if patient.get("email"):
        html = _build_email_html(
            patient, appointment,
            title="Appointment Cancelled",
            intro=(
                "Your appointment has been cancelled as requested. "
                "We hope to see you again soon."
            ),
        )
        await send_email(
            to=patient["email"],
            subject="Appointment Cancelled — SmileCare Dental",
            html=html,
        )


async def send_reminder(patient: dict, appointment: dict, hours_before: int) -> None:
    """
    Send SMS + email reminder. hours_before is either 24 or 1.

    Same dict shapes as send_booking_confirmation.
    """
    day, date, time = _fmt_dt(appointment["slot_start"])
    service = appointment.get("service", "appointment")
    dentist = appointment.get("dentist", "your dentist")

    if hours_before == 24:
        sms = (
            f"SmileCare Dental: Reminder — your {service} is TOMORROW at {time} "
            f"with {dentist}. Need to reschedule? Call us now."
        )
        email_subject = "Reminder: Your Appointment is Tomorrow"
        email_intro   = (
            "This is a friendly reminder that your appointment is "
            "<strong>tomorrow</strong>. We look forward to seeing you!"
        )
    else:  # 1 hour
        sms = (
            f"SmileCare Dental: Your {service} appointment is in 1 HOUR at {time} "
            f"with {dentist}. We look forward to seeing you!"
        )
        email_subject = "Your Appointment is in 1 Hour"
        email_intro   = (
            "Your appointment is coming up <strong>in just 1 hour</strong>! "
            "Please make sure you are on your way."
        )

    await send_sms(patient["phone"], sms)

    if patient.get("email"):
        html = _build_email_html(
            patient, appointment,
            title=email_subject,
            intro=email_intro,
        )
        await send_email(
            to=patient["email"],
            subject=email_subject,
            html=html,
        )
