# SmileCare Dental Voice AI 🦷🎙️

An intelligent, multi-agent voice receptionist system and real-time administrative dashboard for modern dental clinics.

> **Voice Input (Browser/Web Audio) ──► Deepgram STT ──► LangGraph Agent Supervisor ──► ElevenLabs TTS ──► Audio Output**
>
> Integrated with **Supabase PostgreSQL** for data persistence, **Resend** and **SendPK** for notifications, and a **Next.js Admin Dashboard** for real-time practice management.

---

## 🏗️ Architecture Overview

```mermaid
graph TD
    User([Caller/Browser Mic]) <-->|Raw PCM WebSockets| FastAPI[FastAPI Backend /ws/browser]
    
    %% STT Pipeline
    FastAPI -->|Audio Streams| DG[Deepgram STT]
    DG -->|Text Transcripts| FastAPI
    
    %% Agent Supervisor Core
    subgraph Agentic Brain [LangGraph Multi-Agent Supervisor]
        FastAPI <-->|State Handling| Supervisor[Supervisor Agent main_agent.py]
        Supervisor <--> BookingAgent[Booking Agent]
        Supervisor <--> CancelAgent[Cancellation Agent]
        Supervisor <--> ReschedAgent[Reschedule Agent]
        Supervisor <--> RegAgent[Registration Agent]
    end
    
    %% DB & External Services
    Agentic Brain <-->|Reads/Writes| Supabase[(Supabase Database)]
    Agentic Brain -->|Triggers Notification| SMS[SMS API SendPK]
    Agentic Brain -->|Triggers Notification| Email[Email SDK Resend]
    
    %% TTS Pipeline
    FastAPI -->|Speech Synthesis| ElevenLabs[ElevenLabs TTS]
    ElevenLabs -->|Synthesized Audio| User
    
    %% Admin Interface
    NextJS[Next.js Admin Dashboard] <-->|Real-time Sync| Supabase
```

---

## 🌟 Key Features

1. **Multi-Agent Supervisor Architecture:** Utilizes LangGraph to coordinate specialized sub-agents (`Booking`, `Cancellation`, `Rescheduling`, `Registration`) with scoped system prompts and tool access to ensure high precision and zero hallucinations.
2. **Dynamic Client Hydration & Safety Guards:**
   - Programmatic verification bypass guard preventing prompt-injection attacks.
   - Database level ownership validation to prevent unauthorized updates.
3. **Automated Reminders & Notifications:**
   - Integration with `pg_cron` and `pg_net` in Supabase to run automated scheduling routines (`POST /reminders/send`).
   - Automated SMS confirmation via SendPK and email follow-ups via Resend.
4. **Real-time Admin Dashboard:**
   - Metrics reporting, real-time client layout rendering, call transcript logs, interactive appointment modifiers, patient directory, and dynamic clinic rule controls.

---

## 📂 Project Directory Structure

```text
├── .env                              # Global backend secrets & configuration
├── mind.md                           # Detailed design document (Project Brain)
├── README.md                         # You are here
├── frontend/                         # Browser client for voice testing
│   ├── index.html                    # Web voice console interface
│   └── app.js                        # Web Audio API mic capture & audio playback
├── admin-dashboard/                  # Next.js administrative dashboard
│   ├── package.json                  # Next.js configurations & dependencies
│   ├── tsconfig.json                 # TypeScript rules
│   └── src/
│       ├── lib/
│       │   └── supabase.ts           # Supabase JS client client initializations
│       └── app/
│           ├── layout.tsx            # Navigation Sidebar & top bars
│           ├── page.tsx              # Interactive analytics, metrics, & call feed
│           ├── appointments/         # Appointment editor & list
│           ├── call-logs/            # Live transcripts of AI-to-patient calls
│           ├── patients/             # Patient profile list viewer
│           └── settings/             # Interactive clinic business rules manager
└── backend/                          # FastAPI + LangGraph AI Voice Agent
    ├── main.py                       # Application entry point (mounts frontend at "/")
    ├── config.py                     # Pydantic environment configurations
    ├── pyproject.toml                # Poetry/uv packages specifications
    ├── requirements.txt              # Production dependency locks
    ├── agent/                        # AI core logic and graphs
    │   ├── state.py                  # Conversation State TypedDict
    │   ├── main_agent.py             # Router & supervisor node
    │   └── *_agent.py                # Specialized sub-agents (Booking, etc.)
    ├── database/                     # DB schemas and migrations
    │   ├── schema.sql                # Table structures & initial seed values
    │   └── migrations/               # Database migration files (cron setup, etc.)
    ├── routers/                      # HTTP API routers (Health, Reminders)
    ├── services/                     # Integrations (Deepgram, ElevenLabs, SMS/Email)
    ├── tests/                        # Pytest suite
    └── ws/                           # WebSockets handlers (browser PCM streaming)
```

---

## ⚡ Quick Start

### 1. Prerequisites

- **Python**: `3.11+`
- **Node.js**: `18+` (with `npm`)
- **Package Managers**: [uv](https://docs.astral.sh/uv/) (highly recommended for rapid Python execution), `npm`
- **External Accounts/Credentials**: Supabase, OpenAI (GPT-4o), Deepgram, ElevenLabs, Resend, SendPK

### 2. Database Setup (Supabase)

1. Open your [Supabase Project Console](https://app.supabase.com).
2. Open the **SQL Editor** and create a **New Query**.
3. Copy and run the contents of [`backend/database/schema.sql`](file:///Users/ghurki/ai%20voice%20agnet/backend/database/schema.sql) to initialize the tables and populate the default clinic data.
4. Execute the SQL migrations inside [`backend/database/migrations/`](file:///Users/ghurki/ai%20voice%20agnet/backend/database/migrations/) to register the reminder functions and `pg_cron` jobs.

### 3. Running the Backend & Voice Console

1. Navigate to the `backend` folder and create a `.env` in the root of the project using the variables listed in the **Environment Variables Reference** below.
2. Install dependencies and start the backend:
   ```bash
   cd backend
   uv venv
   source .venv/bin/activate
   uv pip install -r requirements.txt
   uvicorn main:app --reload --port 8000
   ```
3. Open `http://localhost:8000` in your web browser. This loads the voice UI from the `frontend/` folder. Use this page to speak into your microphone and test the live conversational AI agent.

### 4. Running the Admin Dashboard

1. Navigate to the `admin-dashboard` directory:
   ```bash
   cd admin-dashboard
   ```
2. Create an `.env.local` file containing your Supabase credentials:
   ```dotenv
   NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
   NEXT_PUBLIC_SUPABASE_ANON_KEY=your-anon-key
   ```
3. Install packages and start the Next.js development server:
   ```bash
   npm install
   npm run dev
   ```
4. Access the dashboard at `http://localhost:3000`.

---

## ⚙️ Environment Variables Reference

Create a `.env` file in the root workspace folder with the following variables:

```dotenv
# LangGraph & LLM Credentials
OPENAI_API_KEY=your-openai-api-key

# Database Connectivity
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_SERVICE_KEY=your-service-role-key

# Speech/Audio Services
DEEPGRAM_API_KEY=your-deepgram-api-key
ELEVENLABS_API_KEY=your-elevenlabs-api-key
ELEVENLABS_VOICE_ID=21m00Tcm4TlvDq8ikWAM

# Notifications APIs
RESEND_API_KEY=your-resend-api-key
SENDPK_API_KEY=your-sendpk-api-key
CRON_SECRET=your-secure-cron-secret

# Application Hosting
BASE_URL=http://localhost:8000
APP_PORT=8000
```

---

## 🧪 Testing

Run unit tests for the agent nodes and tools using `pytest`:

```bash
cd backend
pytest
```
