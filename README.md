# AI Voice Receptionist — Luxe Salon & Spa

A **production-grade AI voice receptionist and live management console** for salons and spas. Callers dial in (or test via browser) → **Vapi.ai** handles speech-to-text, LLM tool calling, and text-to-speech → **FastAPI** validates availability against business hours and PostgreSQL → confirmed appointments appear **live** on the owner's dashboard alongside call recordings and transcripts.

---

## Key Features

- **Real-Time Voice Reception (Vapi.ai)**: Handles the full Vapi Server URL lifecycle (`assistant-request` with live date/time injection, `tool-calls` for `check_availability` and `save_booking`, `end-of-call-report` persistence to `call_logs`, and `status-update` acknowledgements).
- **Automated Vapi Provisioning**: One-command CLI (`python -m scripts.setup_vapi`) to create or update the Vapi Assistant, system prompt, and custom server tools via the Vapi REST API.
- **3-Layer Availability Engine**:
  1. Checks configured per-weekday business hours (`Mon–Sat 10:00–19:00`, `Sunday` closed) in `business_timezone`.
  2. Checks explicit `TimeSlot.is_available=False` blocks.
  3. Checks existing `confirmed` `Booking` rows to prevent double-booking, returning filtered `alternative_times` when a slot is taken.
- **Live Owner Management Console (`/dashboard`)**:
  - **Overview**: Live metrics (`Today`, `Upcoming`, `Confirmed`, `Total`), weekly schedule cadence chart, treatment mix breakdown, and recent appointments (auto-refreshes every 30s).
  - **Appointments**: Server-side search (`q`), status filters (`All`, `Confirmed`, `Pending`, `Cancelled`), date filters (`Today`, `Upcoming`, specific date), **Confirm / Cancel** actions (`PATCH /bookings/{id}`), and **CSV export**.
  - **Call Logs**: Vapi call history proxy with summary stats, caller/outcome search, and a slide-over **Call dossier** drawer with audio playback and transcript.
  - **Browser Voice Test**: Built-in **Vapi setup** modal and **Test voice call** button (Vapi Web SDK) when `VAPI_PUBLIC_KEY` and `VAPI_ASSISTANT_ID` are configured.
- **Security & Reliability**: Signed `x-vapi-secret` webhook verification, SlowAPI rate limiting, async SQLAlchemy 2.0 + Alembic migrations, and structured JSON logging.

---

## Architecture

```
┌──────────┐   Phone / Web Call   ┌──────────────┐
│  Caller  │ ───────────────────► │   Vapi.ai    │
└──────────┘                      │  (STT / TTS) │
                                  └──────┬───────┘
                                         │ signed POST /vapi/webhook
                                         ▼
                                  ┌──────────────┐
                                  │   FastAPI    │  ← assistant-request / tool-calls / end-of-call-report
                                  │  + SQLAlchemy│  ← 3-layer availability & booking engine
                                  └──────┬───────┘
                                         │
                       ┌─────────────────┴─────────────────┐
                       ▼                                   ▼
                 ┌──────────┐                       ┌──────────┐
                 │ Bookings │    (confirmed rows)    │ CallLogs │  (transcripts & outcomes)
                 └──────────┘                       └──────────┘
                       │                                   │
                       └─────────────────┬─────────────────┘
                                         ▼
                                  ┌──────────────┐
                                  │  PostgreSQL  │
                                  └──────┬───────┘
                                         │
                                         ▼
                            ┌────────────────────────┐
                            │   Owner Dashboard      │
                            │   GET /dashboard       │
                            └────────────────────────┘
```

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Backend** | Python 3.12, FastAPI (async), Uvicorn |
| **Database & ORM** | PostgreSQL 16, SQLAlchemy 2.0 (`asyncpg`), Alembic |
| **Voice AI** | Vapi.ai (Server URL webhooks, Custom Tools, Calls API, Web SDK) |
| **LLM** | Groq (`llama-3.3-70b-versatile`) & LangGraph state machine |
| **Frontend** | Vanilla HTML / CSS / JS (Fraunces + Plus Jakarta Sans, no build step) |
| **Testing** | `pytest`, `pytest-asyncio`, `httpx` |

---

## Project Structure

```
ai-voice-receptionist/
├── app/
│   ├── main.py                     # FastAPI app, lifespan, static mount, /dashboard
│   ├── config.py                   # Pydantic-settings (.env) + business hours/services
│   ├── api/
│   │   ├── webhook.py              # POST /vapi/webhook (full Vapi lifecycle)
│   │   ├── bookings.py             # GET /bookings (search/date/status) & PATCH /bookings/{id}
│   │   ├── dashboard.py            # GET /dashboard_api/overview, /metrics, POST /vapi-config
│   │   ├── call_logs.py            # GET /call-logs, /{id}, /{id}/recording (Vapi proxy)
│   │   └── health.py               # GET /health (DB liveness check)
│   ├── services/
│   │   ├── booking_service.py      # check_availability, save_booking, alternative times
│   │   ├── vapi_service.py         # Dynamic prompt builder & Vapi Assistant sync
│   │   └── groq_client.py          # Async Groq LLM wrapper
│   ├── db/
│   │   ├── models.py               # Booking, TimeSlot, CallLog ORM models
│   │   └── session.py              # Async engine + Alembic startup runner
│   ├── graph/                      # LangGraph conversation state machine
│   └── static/                     # Owner dashboard (index.html, dashboard.css, dashboard.js)
├── scripts/
│   └── setup_vapi.py               # CLI to create/update Vapi Assistant & tools
├── tests/                          # Unit & integration tests
├── alembic/                        # Database migrations
├── docker-compose.yml              # PostgreSQL + app services
└── .env.example                    # Environment variable template
```

---

## Quick Start (Local Development)

### 1. Configure Environment
```powershell
copy .env.example .env
# Edit .env and set GROQ_API_KEY, VAPI_WEBHOOK_SECRET, VAPI_PRIVATE_API_KEY
```

### 2. Start PostgreSQL & FastAPI Server
```powershell
docker compose up -d db
.venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Open **[http://localhost:8000/dashboard](http://localhost:8000/dashboard)** in your browser.

### 3. Connect Vapi (via ngrok / public HTTPS URL)
```powershell
ngrok http 8000
.venv\Scripts\python.exe -m scripts.setup_vapi --server-url https://<your-ngrok-domain>/vapi/webhook
```
Paste the printed `VAPI_ASSISTANT_ID` and your `VAPI_PUBLIC_KEY` into **Vapi setup** on the dashboard (or `.env`) to enable **Test voice call**.

---

## API Endpoints

| Method & Path | Purpose |
|---|---|
| `GET /dashboard` | Owner management console UI |
| `GET /dashboard_api/overview` | Live metrics, weekly cadence, treatment mix, salon config |
| `POST /dashboard_api/vapi-config` | Save `VAPI_PUBLIC_KEY` & `VAPI_ASSISTANT_ID` from UI |
| `GET /bookings` | Paginated bookings with `status`, `date_filter`, and `q` search |
| `PATCH /bookings/{id}` | Confirm, cancel, or reschedule a booking |
| `GET /call-logs` | Paginated Vapi call history joined with local bookings |
| `GET /call-logs/{id}` | Full call summary & parsed transcript |
| `GET /call-logs/{id}/recording` | Proxied Vapi audio recording |
| `POST /vapi/webhook` | Signed Vapi Server URL (`tool-calls`, `assistant-request`, `end-of-call-report`) |
| `GET /health` | Service & PostgreSQL health check |

---

## Running Tests

```powershell
.venv\Scripts\python.exe -m pytest tests/test_vapi_webhook.py tests/test_vapi_service.py tests/test_dashboard.py -v --tb=short
```
