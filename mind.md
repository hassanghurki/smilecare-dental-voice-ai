# SmileCare Dental Voice AI - Project Mind

This document serves as the central brain and architectural reference for the entire SmileCare Dental Voice AI project.

## 1. Project Overview
SmileCare AI is an inbound voice AI receptionist capable of picking up live calls, understanding user intent, verifying identities, and interacting with a Supabase PostgreSQL database to book, reschedule, or cancel dental appointments. 

It handles complex business logic (like 24-hour cancellation rules and specific doctor routing) using a multi-agent supervisor architecture.

Additionally, a Next.js admin dashboard provides clinic administrators with a real-time interface to monitor metrics, view and update appointments, inspect AI call logs, manage patient profiles, and configure clinic settings.

---

## 2. Technology Stack
*   **Backend Framework**: FastAPI (Python)
*   **Speech-to-Text (STT)**: Deepgram (streaming `nova-2` model)
*   **Text-to-Speech (TTS)**: ElevenLabs (streaming `eleven_turbo_v2`)
*   **LLM & Agent Orchestration**: LangChain & LangGraph (OpenAI `gpt-4o`)
*   **Database**: Supabase (PostgreSQL)
*   **Voice/Telephony Interfaces**:
    *   *Primary/Testing*: Native Browser Web Audio API (WebSockets) via `/ws/browser`
*   **Admin Dashboard**: Next.js (React, TypeScript, Tailwind/Vanilla CSS)
*   **SMS Notifications**: SendPK HTTP GET API (`sendpk.com`)
*   **Email Notifications**: Resend Python SDK
*   **Scheduled Reminders**: Supabase pg_cron + pg_net → FastAPI `POST /reminders/send`

---

## 3. The Multi-Agent Architecture
To prevent hallucinations and restrict AI capabilities based on context, the system uses LangGraph to orchestrate multiple specialized sub-agents.

### The Supervisor (`main_agent.py`)
Acts as the router. Does not book or cancel directly.
*   **Responsibilities**:
    1. Verify identity using patient phone number (`check_patient`).
    2. Register new patients (`activate_registration_agent`).
    3. Answer basic clinic FAQs (`search_faq`).
    4. Detect intent and route to the correct sub-agent.
    5. Handle emergencies (`escalate_to_human`).

### Sub-Agents
Each sub-agent has a highly restricted system prompt and a narrow set of tools. They do not hang up the call; they return control to the supervisor when finished.
*   **`booking_agent.py`**:
    *   Tools: `check_availability`, `book_appointment`.
*   **`cancellation_agent.py`**:
    *   Tools: `get_patient_appointments`, `cancel_appointment`.
*   **`reschedule_agent.py`**:
    *   Tools: `get_patient_appointments`, `check_availability`, `reschedule_appointment`.
*   **`registration_agent.py`**:
    *   Tools: `register_patient`. (Triggered by the supervisor when a phone number is unknown).

### State Management (`state.py`)
State is passed seamlessly between nodes using `DentalCallState`. 
Session persistence is handled in `ws/browser_handler.py` via an in-memory dictionary `browser_sessions` keyed by `call_sid` to retain conversation history across WebSocket chunks.
To ensure accurate relative date calculations (e.g., resolving "tomorrow"), today's date is dynamically appended to the supervisor's prompt at initialization.

### Security Features & Programmatic Guards
To protect integrity and restrict operation scopes:
*   **Prompt-Injection Bypass Guard (`main_agent.py`)**: Programmatic check in `supervisor_node` to reject verification bypasses. If the LLM attempts to route or set `verified=true` without a matching backend tool check (from `check_patient` or `activate_registration_agent`), the supervisor flags the request and retains `verified=false`.
*   **Ownership Validation (`tools.py`)**: `cancel_appointment` and `reschedule_appointment` require patient ownership checks against Supabase before allowing any modification, preventing malicious patient-ID cross-talk.

---

## 4. Clinic Rules & Business Logic

### General Operations
*   **Hours**: Mon-Sat 9:00 AM - 7:00 PM. Closed Sundays.
*   **Lunch Block**: 1:00 PM - 3:00 PM daily.
*   **Scheduling Buffer**: 15 minutes required between appointments.
*   **Cancellation Policy**: Cancellations and rescheduling must be done at least **24 hours** in advance (enforced programmatically in `agent/tools.py`).

### Staff & Specializations
*   **Dr. Raza**: General dentistry.
*   **Dr. Malik**: Endodontics (Root Canal Specialist).
*   **Dr. Khan**: Orthodontics (Braces exclusively).
*   **Dr. Nadia Iqbal**: General dentistry.

### Services & Constraints
*   **General Cleaning** (45 min)
*   **Teeth Whitening** (60 min)
*   **Braces** (90 min): ALWAYS requires a 'Braces Consultation' first, never a direct treatment. Must be booked with Dr. Khan.
*   **Root Canal / Extraction** (60-90 min): Agent MUST warn the patient that an X-ray may be required before booking. Must be booked with Dr. Malik.
*   **Emergencies**: Urgent pain, bleeding, or severe swelling triggers immediate escalation to a human.

---

## 5. Directory Structure
```text
├── .env                              # Secrets (OpenAI, Supabase, Deepgram, ElevenLabs,
│                                     #   SendPK, Resend, CRON_SECRET)
├── mind.md                           # You are here
├── frontend/                         # Browser UI for testing the voice agent
│   ├── index.html                    # Browser voice UI page
│   └── app.js                        # Web Audio API mic capture & WebSocket streaming
├── admin-dashboard/                  # Next.js administrative dashboard
│   ├── .env.local                    # Environment variables for Supabase connection
│   ├── package.json                  # Dependencies and scripts
│   ├── tsconfig.json                 # TypeScript configuration
│   └── src/
│       ├── lib/
│       │   └── supabase.ts           # Supabase client initialization
│       └── app/
│           ├── layout.tsx            # Core layout wrapper & sidebar navigation
│           ├── page.tsx              # Dashboard overview (metrics & recent calls)
│           ├── globals.css           # Global styles and styling variables
│           ├── page.module.css       # Page styling module
│           ├── appointments/
│           │   └── page.tsx          # Appointments list & status editor
│           ├── call-logs/
│           │   └── page.tsx          # Real-time logs of agent conversations
│           ├── patients/
│           │   └── page.tsx          # Patient profile database viewer
│           └── settings/
│               └── page.tsx          # Clinic operational rules configurator
└── backend/                          # LangGraph + FastAPI Voice Agent backend
    ├── main.py                       # FastAPI entry point, mounts routers and frontend
    ├── config.py                     # Pydantic settings validation
    ├── pyproject.toml                # Build system and Python package configurations
    ├── requirements.txt              # Backend library dependencies
    ├── test_behavioral_vulnerabilities.py # Resilience and prompt-injection testing script
    ├── agent/
    │   ├── state.py                  # DentalCallState TypedDict
    │   ├── tools.py                  # LangChain @tool definitions (fires notifications)
    │   ├── main_agent.py             # Supervisor LangGraph node
    │   ├── booking_agent.py          # Booking LangGraph node
    │   ├── cancellation_agent.py     # Cancellation LangGraph node
    │   ├── reschedule_agent.py       # Reschedule LangGraph node
    │   └── registration_agent.py     # Registration LangGraph node
    ├── database/
    │   ├── client.py                 # Supabase client initialization
    │   ├── schema.sql                # Raw SQL for tables and seed data
    │   └── migrations/
    │       ├── add_reminder_columns.sql  # Adds reminder_24h_sent / reminder_1h_sent
    │       └── setup_cron.sql            # pg_cron job calling /reminders/send
    ├── routers/
    │   ├── health.py                 # Health router
    │   └── reminders.py              # POST /reminders/send (cron endpoint)
    ├── services/
    │   ├── deepgram_service.py       # WebSocket STT integration
    │   ├── elevenlabs_service.py     # HTTP TTS integration (MP3)
    │   └── notifications.py          # SMS (SendPK) + Email (Resend) functions
    ├── tests/
    │   ├── test_supervisor.py        # Unit tests for main supervisor agent
    │   └── test_tools.py             # Unit tests for tools
    ├── utils/
    │   └── logger.py                 # Logger initialization utility
    └── ws/
        └── browser_handler.py        # Raw PCM audio websocket for browser testing
```
