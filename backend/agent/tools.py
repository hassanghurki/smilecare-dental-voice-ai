from typing import Optional, List, Dict
from datetime import datetime, timezone, timedelta
from langchain_core.tools import tool
from database.client import get_client
from utils.logger import get_logger
from services.notifications import send_booking_confirmation, send_cancellation_notice
from dateutil import parser
import asyncio
import json
import re

logger = get_logger(__name__)

@tool
def check_patient(phone_number: str) -> str:
    """
    Checks if a patient exists in the database by their phone number.
    Returns patient details if found, or a message indicating they are new.
    Phone number must be digits only and at least 11 digits long.
    """
    # ── Validate: strip all non-digit characters first ────────────────────
    cleaned = re.sub(r"\D", "", phone_number)
    if len(cleaned) < 11:
        return json.dumps({
            "status": "invalid_input",
            "message": (
                f"Phone number '{phone_number}' only has {len(cleaned)} digit(s) after cleaning. "
                "A valid phone number must have at least 11 digits. "
                "Please ask the patient to say their full phone number again, all at once."
            )
        })

    db = get_client()
    try:
        result = db.table("patients").select("id, name, phone_number, email").eq("phone_number", cleaned).single().execute()
        if result.data:
            return json.dumps({"status": "existing", "patient": result.data})
    except Exception as e:
        # Expected if patient not found, single() raises an error when 0 rows are found
        pass
    return json.dumps({"status": "new", "message": "Patient not found. Must register."})

@tool
def check_availability(service_name: str, preferred_date: str) -> str:
    """
    Checks for available appointment slots for a given service on a specific date (YYYY-MM-DD).
    Returns a list of available times or an explanation if none are available.
    The date must be today or in the future — past dates are not valid.
    """
    db = get_client()
    try:
        # ── Guard: reject past dates ───────────────────────────────────────
        target_date = parser.parse(preferred_date).date()
        today = datetime.now().date()
        if target_date < today:
            return (
                f"The requested date ({preferred_date}) has already passed. "
                "Please ask the patient for a future date."
            )
        # ──────────────────────────────────────────────────────────────────

        # Find service to get duration and rules
        service_res = db.table("services").select("*").eq("name", service_name).execute()
        if not service_res.data:
             return f"Service '{service_name}' not found."
        service = service_res.data[0]
        duration = service["duration_minutes"]
        specialist = service["specialist_only"]

        # Find matching staff
        staff_query = db.table("staff").select("*").eq("is_active", True)
        if specialist:
            staff_query = staff_query.eq("specialization", specialist)
        staff_res = staff_query.execute()
        if not staff_res.data:
            return f"No staff available for {service_name}."
        
        available_slots = []
        weekday = target_date.strftime("%A").lower()

        # Business rules
        if weekday == "sunday":
             return "Clinic is closed on Sundays."

        for doctor in staff_res.data:
            if weekday not in doctor["working_days"]:
                continue
            
            # Simple slot generation logic for demonstration
            # In a real system, you'd query the appointments table and find gaps
            start_time = datetime.strptime(doctor["working_start"], "%H:%M:%S").time()
            end_time = datetime.strptime(doctor["working_end"], "%H:%M:%S").time()
            
            # Generate slots (simplified)
            current_dt = datetime.combine(target_date, start_time)
            end_dt = datetime.combine(target_date, end_time)
            
            while current_dt + timedelta(minutes=duration) <= end_dt:
                # Check lunch break (1-3 PM)
                if current_dt.hour >= 13 and current_dt.hour < 15:
                    current_dt += timedelta(minutes=15)
                    continue
                
                # Format for readability
                slot_str = current_dt.strftime("%H:%M")
                
                # Query appointments to see if this specific slot is taken (simplified check)
                # Proper check would see if any appointment overlaps
                apt_check = db.table("appointments").select("id").eq("staff_id", doctor["id"]).gte("scheduled_at", current_dt.isoformat()).lt("scheduled_at", (current_dt + timedelta(minutes=duration)).isoformat()).execute()
                
                if not apt_check.data:
                    available_slots.append(f"{slot_str} with {doctor['name']}")
                
                current_dt += timedelta(minutes=duration + 15) # 15 min buffer
                
            if len(available_slots) >= 3: # Just return a few options
                break

        if available_slots:
            return f"Available slots on {preferred_date}: " + ", ".join(available_slots[:5])
        return f"No availability on {preferred_date}."

    except Exception as e:
        logger.error(f"Error checking availability: {e}")
        return f"Error checking availability: {str(e)}"

@tool
def book_appointment(patient_id: str, call_log_id: str, service_name: str, doctor_name: str, datetime_iso: str, notes: str = "") -> str:
    """
    Books an appointment. 
    datetime_iso must be a valid ISO 8601 string (e.g., '2024-10-25T10:00:00Z').
    The datetime must be in the future — past datetimes are rejected.
    """
    db = get_client()
    try:
        # ── Guard: reject past datetimes ───────────────────────────────────
        local_tz = datetime.now().astimezone().tzinfo
        requested_dt = parser.parse(datetime_iso)
        requested_dt = requested_dt.replace(tzinfo=local_tz)
        
        if requested_dt < datetime.now(local_tz):
            return (
                f"Cannot book appointment in the past ({datetime_iso}). "
                "Please choose a future date and time."
            )
        # ──────────────────────────────────────────────────────────────────

        service_res = db.table("services").select("*").eq("name", service_name).execute()
        if not service_res.data:
            return f"Service '{service_name}' not found."
        service = service_res.data[0]

        doctor_res = db.table("staff").select("*").eq("name", doctor_name).execute()
        if not doctor_res.data:
            return f"Doctor '{doctor_name}' not found."
        doctor = doctor_res.data[0]
        
        result = db.table("appointments").insert({
            "patient_id": patient_id,
            "call_log_id": call_log_id,
            "staff_id": doctor["id"],
            "service_id": service["id"],
            "scheduled_at": requested_dt.isoformat(),
            "duration_minutes": service["duration_minutes"],
            "status": "scheduled",
            "notes": notes
        }).execute()
        
        if result.data:
            # ── Fire booking confirmation notification in background ───────────
            try:
                patient_res = db.table("patients").select("id, name, phone_number, email").eq("id", patient_id).single().execute()
                if patient_res.data:
                    p = patient_res.data
                    patient_dict = {
                        "id":    p["id"],
                        "name":  p.get("name", "Patient"),
                        "phone": p.get("phone_number", ""),
                        "email": p.get("email"),
                    }
                    appt_dict = {
                        "id":         result.data[0]["id"],
                        "service":    service["name"],
                        "slot_start": requested_dt,
                        "dentist":    doctor["name"],
                        "location":   "SmileCare Dental Clinic",
                    }
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        loop.create_task(send_booking_confirmation(patient_dict, appt_dict))
            except Exception as notif_exc:
                logger.warning(f"Could not fire booking confirmation notification: {notif_exc}")
            # ────────────────────────────────────────────────────────────────
            return "Appointment booked successfully."
        return "Failed to book appointment."
    except Exception as e:
        logger.error(f"Error booking appointment: {e}")
        return f"Error booking appointment: {str(e)}"

@tool
def escalate_to_human(reason: str) -> str:
    """
    Escalates the call to a human immediately.
    Use this for urgent pain, swelling, or emergencies.
    """
    # In a real system, this might trigger a webhook to Twilio to transfer the call
    logger.warning(f"ESCALATING TO HUMAN: {reason}")
    return "The system is escalating the call. Inform the patient they will be transferred to a human staff member shortly."

@tool
def get_patient_appointments(patient_id: str) -> str:
    """
    Retrieves upcoming confirmed appointments for a patient.
    """
    db = get_client()
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        res = db.table("appointments").select("id, scheduled_at, duration_minutes, services(name), staff(name)").eq("patient_id", patient_id).eq("status", "scheduled").gte("scheduled_at", now_iso).execute()
        if not res.data:
            return "No upcoming appointments found."
        
        appts = []
        for appt in res.data:
            dt = parser.parse(appt["scheduled_at"])
            local_tz = datetime.now().astimezone().tzinfo
            dt_local = dt.astimezone(local_tz)
            appts.append(f"ID: {appt['id']}, Date: {dt_local.strftime('%Y-%m-%d %H:%M')}, Service: {appt['services']['name']}, Doctor: {appt['staff']['name']}")
        return "\n".join(appts)
    except Exception as e:
        logger.error(f"Error getting appointments: {e}")
        return f"Error getting appointments: {str(e)}"

@tool
def cancel_appointment(appointment_id: str, patient_id: str) -> str:
    """
    Cancels an appointment. Enforces the 24-hour notice rule.
    Requires the patient_id of the verified patient requesting the cancellation to verify ownership.
    """
    db = get_client()
    try:
        appt_res = db.table("appointments").select("scheduled_at, patient_id").eq("id", appointment_id).execute()
        if not appt_res.data:
            return "Appointment not found."
        
        appt = appt_res.data[0]
        if appt["patient_id"] != patient_id:
            logger.warning(f"Security Alert: Patient {patient_id} tried to cancel appointment {appointment_id} owned by {appt['patient_id']}")
            return "Unauthorized. This appointment does not belong to you."
            
        scheduled_at = parser.parse(appt["scheduled_at"])
        now = datetime.now(timezone.utc)
        
        if scheduled_at - now < timedelta(hours=24):
            return "Cannot cancel. Appointment is within 24 hours. Policy requires 24h notice."
            
        res = db.table("appointments").update({"status": "cancelled"}).eq("id", appointment_id).execute()
        if res.data:
            # ── Fire cancellation notice notification in background ────────────
            try:
                patient_res = db.table("patients").select("id, name, phone_number, email").eq("id", patient_id).single().execute()
                full_appt   = db.table("appointments").select("id, scheduled_at, services(name), staff(name)").eq("id", appointment_id).single().execute()
                if patient_res.data and full_appt.data:
                    p = patient_res.data
                    a = full_appt.data
                    patient_dict = {
                        "id":    p["id"],
                        "name":  p.get("name", "Patient"),
                        "phone": p.get("phone_number", ""),
                        "email": p.get("email"),
                    }
                    appt_dict = {
                        "id":         a["id"],
                        "service":    a.get("services", {}).get("name", "appointment") if a.get("services") else "appointment",
                        "slot_start": parser.parse(a["scheduled_at"]),
                        "dentist":    a.get("staff", {}).get("name", "your dentist") if a.get("staff") else "your dentist",
                        "location":   "SmileCare Dental Clinic",
                    }
                    loop = asyncio.get_event_loop()
                    if loop.is_running():
                        loop.create_task(send_cancellation_notice(patient_dict, appt_dict))
            except Exception as notif_exc:
                logger.warning(f"Could not fire cancellation notice notification: {notif_exc}")
            # ────────────────────────────────────────────────────────────────
            return "Appointment cancelled successfully."
        return "Failed to cancel appointment."
    except Exception as e:
        logger.error(f"Error cancelling appointment: {e}")
        return f"Error cancelling appointment: {str(e)}"

@tool
def reschedule_appointment(appointment_id: str, new_datetime_iso: str, doctor_name: str, patient_id: str) -> str:
    """
    Reschedules an existing appointment to a new date/time with a specific doctor.
    Requires the patient_id of the verified patient requesting the rescheduling to verify ownership.
    You must verify availability first using check_availability.
    """
    db = get_client()
    try:
        # Get existing appointment details
        appt_res = db.table("appointments").select("*").eq("id", appointment_id).execute()
        if not appt_res.data:
            return "Appointment not found."
        
        appt = appt_res.data[0]
        if appt["patient_id"] != patient_id:
            logger.warning(f"Security Alert: Patient {patient_id} tried to reschedule appointment {appointment_id} owned by {appt['patient_id']}")
            return "Unauthorized. This appointment does not belong to you."
            
        scheduled_at = parser.parse(appt["scheduled_at"])
        now = datetime.now(timezone.utc)
        
        if scheduled_at - now < timedelta(hours=24):
             return "Cannot reschedule. Existing appointment is within 24 hours. Policy requires 24h notice."

        # Get doctor ID
        doctor_res = db.table("staff").select("id").eq("name", doctor_name).execute()
        if not doctor_res.data:
             return f"Doctor {doctor_name} not found."
             
        local_tz = datetime.now().astimezone().tzinfo
        requested_new_dt = parser.parse(new_datetime_iso)
        requested_new_dt = requested_new_dt.replace(tzinfo=local_tz)
             
        # Update the appointment
        res = db.table("appointments").update({
            "scheduled_at": requested_new_dt.isoformat(),
            "staff_id": doctor_res.data[0]["id"]
        }).eq("id", appointment_id).execute()
        
        if res.data:
            return "Appointment rescheduled successfully."
        return "Failed to reschedule appointment."
    except Exception as e:
        logger.error(f"Error rescheduling appointment: {e}")
        return f"Error rescheduling appointment: {str(e)}"

@tool
def search_faq(query: str) -> str:
    """
    Searches the clinic's knowledge base for answers to common questions (hours, location, pricing, insurance).
    Uses semantic vector similarity matching with OpenAI embeddings and pgvector.
    """
    from openai import OpenAI
    from config import settings
    
    db = get_client()
    try:
        # 1. Generate query embedding using OpenAI
        client = OpenAI(api_key=settings.openai_api_key)
        response = client.embeddings.create(
            input=query,
            model="text-embedding-3-small"
        )
        query_embedding = response.data[0].embedding
        
        # 2. Call the match_documents RPC function in Supabase
        res = db.rpc("match_documents", {
            "query_embedding": query_embedding,
            "match_threshold": 0.3,  # Cosine similarity threshold
            "match_count": 1
        }).execute()
        
        if res.data and len(res.data) > 0:
            best_match = res.data[0]
            logger.info(f"FAQ semantic match found: '{best_match['question']}' with similarity {best_match['similarity']:.3f}")
            return f"FAQ Answer: {best_match['answer']}"
                 
        return "I couldn't find a specific answer, but generally we are open Mon-Sat 9AM-7PM. Please ask our staff during your visit for more details."
    except Exception as e:
        logger.error(f"Error searching FAQ semantically: {e}")
        return f"Error searching FAQ: {str(e)}"

