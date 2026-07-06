"""
reminders.py — FastAPI router for appointment reminder dispatch.

Endpoint: POST /reminders/send
Called by Supabase pg_cron every 15 minutes.
Protected by X-Cron-Secret header.

Queries the appointments table for:
  - 24h window: scheduled_at BETWEEN now+23h45m AND now+24h15m, reminder_24h_sent=false
  -  1h window: scheduled_at BETWEEN now+45m AND now+75m,       reminder_1h_sent=false

For each match: fetches patient, sends reminder, marks flag as true (idempotent).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Header, HTTPException
from dateutil import parser as dateutil_parser

from config import settings
from database.client import get_client
from services.notifications import send_reminder

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/send", summary="Dispatch appointment reminders (cron endpoint)")
async def send_reminders(x_cron_secret: str | None = Header(default=None)):
    """
    Called by Supabase pg_cron every 15 minutes.

    Authentication: X-Cron-Secret header must match CRON_SECRET env var.

    Returns:
        {"sent_24h": int, "sent_1h": int}
    """
    # ── Auth ──────────────────────────────────────────────────────────────
    if not x_cron_secret or x_cron_secret != settings.cron_secret:
        raise HTTPException(status_code=401, detail="Unauthorized: invalid or missing X-Cron-Secret")

    db = get_client()
    now = datetime.now(timezone.utc)

    sent_24h = 0
    sent_1h  = 0

    # ── 24-hour window: now+23h45m → now+24h15m ───────────────────────────
    window_24h_start = (now + timedelta(hours=23, minutes=45)).isoformat()
    window_24h_end   = (now + timedelta(hours=24, minutes=15)).isoformat()

    # ── 1-hour window: now+45m → now+75m ──────────────────────────────────
    window_1h_start  = (now + timedelta(minutes=45)).isoformat()
    window_1h_end    = (now + timedelta(minutes=75)).isoformat()

    try:
        # Query 24h reminders
        res_24h = (
            db.table("appointments")
            .select("id, patient_id, scheduled_at, services(name), staff(name)")
            .eq("status", "scheduled")
            .eq("reminder_24h_sent", False)
            .gte("scheduled_at", window_24h_start)
            .lte("scheduled_at", window_24h_end)
            .execute()
        )

        # Query 1h reminders
        res_1h = (
            db.table("appointments")
            .select("id, patient_id, scheduled_at, services(name), staff(name)")
            .eq("status", "scheduled")
            .eq("reminder_1h_sent", False)
            .gte("scheduled_at", window_1h_start)
            .lte("scheduled_at", window_1h_end)
            .execute()
        )

    except Exception as exc:
        logger.error("Supabase query failed in /reminders/send: %s", exc)
        raise HTTPException(status_code=500, detail=f"Database query failed: {exc}") from exc

    # ── Process 24h reminders ─────────────────────────────────────────────
    for appt in (res_24h.data or []):
        try:
            patient = _fetch_patient(db, appt["patient_id"])
            if not patient:
                logger.warning("Patient %s not found for 24h reminder (appt %s)", appt["patient_id"], appt["id"])
                continue

            appointment = _build_appt_dict(appt)
            await send_reminder(patient, appointment, hours_before=24)

            # Mark as sent — idempotency guard
            db.table("appointments").update({"reminder_24h_sent": True}).eq("id", appt["id"]).execute()
            sent_24h += 1
            logger.info("24h reminder sent for appointment %s", appt["id"])

        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to process 24h reminder for appt %s: %s", appt["id"], exc)

    # ── Process 1h reminders ──────────────────────────────────────────────
    for appt in (res_1h.data or []):
        try:
            patient = _fetch_patient(db, appt["patient_id"])
            if not patient:
                logger.warning("Patient %s not found for 1h reminder (appt %s)", appt["patient_id"], appt["id"])
                continue

            appointment = _build_appt_dict(appt)
            await send_reminder(patient, appointment, hours_before=1)

            # Mark as sent — idempotency guard
            db.table("appointments").update({"reminder_1h_sent": True}).eq("id", appt["id"]).execute()
            sent_1h += 1
            logger.info("1h reminder sent for appointment %s", appt["id"])

        except Exception as exc:  # noqa: BLE001
            logger.error("Failed to process 1h reminder for appt %s: %s", appt["id"], exc)

    logger.info("Reminder job complete: sent_24h=%d sent_1h=%d", sent_24h, sent_1h)
    return {"sent_24h": sent_24h, "sent_1h": sent_1h}


# ── Private helpers ────────────────────────────────────────────────────────

def _fetch_patient(db, patient_id: str) -> dict | None:
    """Fetch a patient record from Supabase by ID. Returns None if not found."""
    try:
        res = db.table("patients").select("id, name, phone_number, email").eq("id", patient_id).single().execute()
        if res.data:
            return {
                "id":    res.data["id"],
                "name":  res.data.get("name", "Patient"),
                "phone": res.data.get("phone_number", ""),
                "email": res.data.get("email"),
            }
    except Exception as exc:
        logger.error("Failed to fetch patient %s: %s", patient_id, exc)
    return None


def _build_appt_dict(appt: dict) -> dict:
    """
    Build the appointment dict expected by send_reminder() from a Supabase row.

    The Supabase select with joins returns:
        appt["services"]["name"]  → service name
        appt["staff"]["name"]     → dentist name
    """
    slot_start = dateutil_parser.parse(appt["scheduled_at"])
    return {
        "id":         appt["id"],
        "service":    appt.get("services", {}).get("name", "appointment") if appt.get("services") else "appointment",
        "slot_start": slot_start,
        "dentist":    appt.get("staff", {}).get("name", "your dentist") if appt.get("staff") else "your dentist",
        "location":   "SmileCare Dental Clinic",
    }
