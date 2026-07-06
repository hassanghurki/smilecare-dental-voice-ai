from database.client import get_client
import time

_cache = {
    "data": None,
    "last_fetched": 0
}
CACHE_TTL_SECONDS = 60  # Cache for 60 seconds

def fetch_active_services_and_staff():
    """
    Fetches active staff and active services dynamically from Supabase,
    and returns formatted string representations for prompt injection.
    Uses an in-memory cache to prevent database query latency on every conversation turn.
    """
    now = time.time()
    if _cache["data"] is not None and (now - _cache["last_fetched"]) < CACHE_TTL_SECONDS:
        return _cache["data"]

    try:
        db = get_client()
        # Fetch active staff
        staff_res = db.table("staff").select("name, title, specialization").eq("is_active", True).execute()
        # Fetch active services
        services_res = db.table("services").select("name, duration_minutes, specialist_only").eq("is_active", True).execute()
        
        staff_list = []
        for s in (staff_res.data or []):
            spec_label = s.get('specialization', 'general')
            if spec_label == 'general':
                spec_desc = 'General dentistry'
            else:
                spec_desc = f"{spec_label.capitalize()} specialist"
            staff_list.append(f"- {s['name']} — {spec_desc}")
        
        services_list = []
        for sv in (services_res.data or []):
            spec_only = sv.get('specialist_only')
            if spec_only:
                # find doctor with this specialization
                docs_with_spec = [d['name'] for d in (staff_res.data or []) if d.get('specialization') == spec_only]
                if docs_with_spec:
                    doc_clause = f", with {', '.join(docs_with_spec)} only"
                else:
                    doc_clause = ""
            else:
                doc_clause = ""
            services_list.append(f"- \"{sv['name']}\" — {sv['duration_minutes']} minutes{doc_clause}")
            
        services_str = "\n".join(services_list)
        staff_str = "\n".join(staff_list)
        
        _cache["data"] = (services_str, staff_str)
        _cache["last_fetched"] = now
        return services_str, staff_str
    except Exception as e:
        # Fallback to defaults if DB fails (useful for local offline testing)
        fallback_data = (
            "- \"General Checkup & Cleaning\" — 60 minutes\n"
            "- \"Orthodontics Consultation\" — 45 minutes\n"
            "- \"Braces / Aligner Treatment\" — 60 minutes, with Dr. Ayesha Khan only\n"
            "- \"Root Canal Treatment\" — 90 minutes, with Dr. Bilal Malik only",
            
            "- Dr. Sara Ahmed — General dentistry\n"
            "- Dr. Omar Farooq — General dentistry\n"
            "- Dr. Bilal Malik — Endodontics specialist\n"
            "- Dr. Ayesha Khan — Orthodontics specialist"
        )
        if _cache["data"] is not None:
            return _cache["data"]
        return fallback_data
