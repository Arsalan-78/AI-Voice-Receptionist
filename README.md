# 🎙️ AI Voice Receptionist — Salon Booking System

A **production-grade voice AI receptionist** for salons & spas. A caller dials a phone number → Vapi (voice AI) answers → natural conversation about appointment → FastAPI backend verifies availability against business hours & confirmed bookings → saves a confirmed appointment to PostgreSQL.

Built with **async Python**, exhaustive test coverage, real voice integration, and Docker 1-click local deployment.

---

## ✨ Key Features

- 📞 **Real phone call handling** via Vapi.ai (speech-to-text → tool calls → text-to-speech back to caller)
- 🧠 **3-layer smart availability engine** (no phantom "already booked" errors for unseeded time slots)
- 🕙 **Configurable business hours** (Mon–Sat 10:00–19:00, Sunday closed — adjustable per-weekday via env)
- 🚫 **Double-booking protection** (service-level guards + DB transaction safety)
- 📊 **Admin dashboard** (HTML UI with booking stats, confirmed/upcoming lists)
- 🗓️ **Paginated Booking API** and **Vapi call-log proxy API**
- 🔐 **Signed-webhook verification** (Vapi secret header check)
- 🧪 **43/43 automated tests passing** (service-layer, endpoint, booking flow, read-only verification)
- 🐳 **1-command Docker Compose setup** (Postgres + FastAPI app)

---

## 🏗️ Architecture Overview

```
┌──────────┐     Phone Call      ┌──────────────┐
│  Caller  │ ──────────────────► │   Vapi.ai    │
└──────────┘                      │  (STT / TTS) │
                                  └──────┬───────┘
                                         │ signed POST /vapi/webhook
                                         ▼
                                  ┌──────────────┐
                                  │   FastAPI    │  ← business hours validator
                                  │  + SQLAlchemy│  ← availability engine (3-layer)
                                  └──────┬───────┘
                                         │
                       ┌─────────────────┴─────────────────┐
                       ▼                                   ▼
                 ┌──────────┐                       ┌──────────┐
                 │ Bookings │    (confirmed rows)    │TimeSlots │  (is_available blocks)
                 └──────────┘                       └──────────┘
                       │                                   │
                       └─────────────────┬─────────────────┘
                                         ▼
                                  ┌──────────────┐
                                  │  PostgreSQL  │
                                  └──────┬───────┘
                                         │
                                         ▼
            ┌──────────────┐     ┌──────────────┐     ┌──────────────┐
            │GET /bookings │     │GET /dashboard│     │ GET /call-   │
            │ (paginated)  │     │  (admin UI)  │     │    logs      │
            └──────────────┘     └──────────────┘     └──────────────┘
```

### The Availability Engine (Key Design Decision)

The availability engine was **redesigned from a "closed calendar" to a realistic salon-scheduling model** because the previous implementation treated **every missing TimeSlot row as "booked"** — users could only book 7 pre-seeded demo slots.

#### Current `check_availability` logic (READ-ONLY — never writes to the DB):

| Step | Condition | Result |
|---|---|---|
| 1 | `date/time` outside configured business hours / closed weekday | ❌ UNAVAILABLE + alternative times within hours |
| 2 | Explicit `TimeSlot.is_available=False` exists for service+date+time | ❌ UNAVAILABLE + filtered alternatives |
| 3 | Confirmed `Booking` exists (status=confirmed) for service+date+time | ❌ UNAVAILABLE + filtered alternatives |
| 4 | None of the above (TimeSlot row doesn't need to exist) | ✅ AVAILABLE |

#### `save_booking` (only write path):

- Runs the same 3 guards → fails if any fail.
- Inserts `Booking(status=confirmed)`.
- Creates or updates `TimeSlot.is_available=False` atomically so subsequent checks see the slot as occupied.
- Rollback on any DB error.

---

## 🛠️ Tech Stack

| Layer | Choice |
|---|---|
| **Language** | Python 3.12 |
| **Web Framework** | FastAPI (async) |
| **ORM** | SQLAlchemy 2.0 (async, asyncpg driver) |
| **Database** | PostgreSQL 16 (Alembic migrations) |
| **Voice AI** | Vapi.ai (phone + STT/TTS + tool calling) |
| **LLM (groq_client)** | Groq Llama 3.3 70B (async wrapper for prompt flows) |
| **Tests** | pytest + pytest-asyncio (function-scoped loops, engine disposal fixture) |
| **Config** | Pydantic-settings (typed env vars) |
| **Deployment** | Docker + Docker Compose |
| **Logging** | Structured JSON logging |

---

## 📁 Project Structure

```
ai-voice-receptionist/
├── app/
│   ├── main.py                 # FastAPI entrypoint, routes, lifespan
│   ├── config.py               # Typed settings + business hours / slot config
│   ├── db/
│   │   ├── models.py           # Booking, TimeSlot (SQLAlchemy async ORM)
│   │   └── session.py          # Async engine + AsyncSessionLocal
│   ├── services/
│   │   ├── booking_service.py  # ⭐ check_availability + save_booking + alt-times
│   │   └── groq_client.py      # Groq LLM async wrapper
│   ├── graph/                  # LangGraph state machine (greeting → save)
│   │   ├── state.py, nodes.py, graph.py
│   ├── api/
│   │   ├── bookings.py         # GET /bookings (paginated)
│   │   ├── dashboard.py        # GET /dashboard (HTML) + GET /dashboard_api/metrics
│   │   ├── call_logs.py        # GET /call-logs (Vapi API proxy)
│   │   ├── webhook.py          # POST /vapi/webhook (signed, tool-calls)
│   │   └── health.py           # GET /health
│   └── utils/logging_config.py
├── tests/
│   ├── conftest.py             # Async engine disposal fixture
│   ├── test_booking_service.py # ⭐ 19 tests — requirements A..G
│   ├── test_graph.py           # LangGraph node / edge tests
│   ├── test_dashboard.py       # Dashboard metrics + HTML endpoints
│   └── test_vapi_webhook.py    # Webhook auth, availability + save booking calls
├── alembic/
│   └── versions/0001_initial_schema.py
├── docker-compose.yml
├── Dockerfile
├── pytest.ini
├── requirements.txt
└── .env.example
```

---

## 🚀 Running Locally (1-command Docker)

### Prerequisites
- Docker Desktop running
- `.env` populated (copy `.env.example`)

```bash
cd ai-voice-receptionist
cp .env.example .env       # Windows: copy .env.example .env
# Edit .env → set GROQ_API_KEY, VAPI_WEBHOOK_SECRET

docker compose up -d --build

# Run migrations (first run only)
docker compose exec -T app alembic upgrade head

# Optional: seed demo data
docker compose exec -T -e PYTHONPATH=/app app python3 /app/scripts/seed_demo_data.py
```

**Endpoints:**
| URL | Purpose |
|---|---|
| http://localhost:8000/health | Liveness + DB check |
| http://localhost:8000/docs | Swagger UI (dev) |
| http://localhost:8000/dashboard | Admin dashboard |
| http://localhost:8000/bookings | Paginated bookings API |
| http://localhost:8000/call-logs | Vapi call logs |
| `POST http://localhost:8000/vapi/webhook` | Webhook entrypoint |

---

## 🧪 Test Results (43/43 Passing ✅)

```
$ docker compose exec -T app python3 -m pytest tests/ -v --tb=short
```

### Booking Service Tests (`test_booking_service.py` — requirements coverage)

| Test | Requirement | Status |
|---|---|---|
| `test_A_available_no_timeslot_within_hours_no_booking` | **A.** No TimeSlot + within hours + no booking → AVAILABLE | ✅ |
| `test_B_unavailable_existing_confirmed_booking` | **B.** Confirmed Booking exists → UNAVAILABLE | ✅ |
| `test_C_unavailable_explicit_blocked_timeslot` | **C.** TimeSlot.is_available=False → UNAVAILABLE | ✅ |
| `test_D_unavailable_no_timeslot_outside_hours` | **D.** No TimeSlot + outside hours → UNAVAILABLE | ✅ |
| `test_E_unavailable_sunday` | **E.** Closed weekday (Sunday) → UNAVAILABLE | ✅ |
| `test_F_check_availability_read_only` | **F.** No TimeSlot/Booking rows created by check_availability | ✅ |
| `test_G_save_booking_and_double_booking_prevention` | **G.** Booking created, TimeSlot marked False, 2nd save rejected | ✅ |
| `test_business_hours_helper_wednesday` | Helper — Mon–Sat 10:00–18:59:59 passes | ✅ |
| `test_business_hours_helper_sunday_closed` | Helper — Sunday returns False | ✅ |
| `test_business_hours_helper_before_opening` | Helper — <10:00 rejected | ✅ |
| `test_business_hours_helper_after_closing` | Helper — ≥19:00 rejected | ✅ |
| `test_business_hours_helper_boundary` | Helper — 10:00 pass, 18:59 pass, 19:00 reject | ✅ |
| `test_generate_alternative_times_wednesday` | Helper — 30-min alt grid 10:00–18:30 | ✅ |
| `test_generate_alternative_times_sunday` | Helper — Sunday returns empty alt list | ✅ |
| `test_booking_service_db_flow_legacy_preserved` | E2E: avail → save → avail | ✅ |
| `test_save_booking_outside_business_hours_rejected` | save_booking 22:00 → success=False | ✅ |
| `test_save_booking_sunday_rejected` | save_booking Sunday → error contains Sunday | ✅ |
| `test_parse_helpers` | parse_date / parse_time multi-format | ✅ |

**Other tests:** 12 LangGraph (nodes + edges) tests, 4 dashboard endpoint tests, 8 webhook tool-call flow tests.

### Full suite output:
```
43 passed in 3.38s
```

---

## 📞 Vapi Tool Calling Setup

1. Go to [vapi.ai dashboard](https://vapi.ai) → create Assistant (e.g., "Salon Receptionist").
2. **Server URL**: `https://<your-public-host>/vapi/webhook` (use ngrok/cloudflared tunnel local dev).
3. **Secret**: match `VAPI_WEBHOOK_SECRET` in `.env`.
4. Add these **Custom Tools** to the Assistant:
   - `check_availability(service, date, time)` — returns `{available, message, alternative_times?}`
   - `save_booking(service, date, time, customer_name, customer_phone)` — returns `{success, booking_id, error?}`
5. Purchase + assign a phone number. When a caller asks "what times do you have tomorrow?" Vapi calls your webhook with tool args.

---

## 🔧 Configurable Business Hours

Set in `config.py` (overridable via future env map support):

```python
business_hours = {
    0: {"open": "10:00", "close": "19:00"},  # Monday
    1: {"open": "10:00", "close": "19:00"},  # Tuesday
    2: {"open": "10:00", "close": "19:00"},  # Wednesday
    3: {"open": "10:00", "close": "19:00"},  # Thursday
    4: {"open": "10:00", "close": "19:00"},  # Friday
    5: {"open": "10:00", "close": "19:00"},  # Saturday
    6: {},                                    # Sunday = closed
}
appointment_slot_minutes = 30
```

Alternative times are returned at this granularity, filtered by confirmed bookings + explicit blocks.

---

## 🚢 Deployment Notes

Free-tier friendly (no credit-card required approach recommended):
- **Local Docker + Cloudflare Tunnel / ngrok** → Vapi points webhook to tunnel URL.
- DB volume in Docker = persistence; backup regularly.

Managed PaaS steps (Railway / Render style):
- `docker build`-friendly image, exposes $PORT.
- Postgres provision → set `DATABASE_URL` → run `alembic upgrade head` via shell.
- Set all env vars: `GROQ_API_KEY`, `VAPI_WEBHOOK_SECRET`, `ENVIRONMENT=production`.

---

## 📈 Production Checklist

- [x] Signed webhook verification (`x-vapi-secret`)
- [x] Service-level + DB-level double-booking protection
- [x] Read-only `check_availability` (verified by test_F)
- [x] 43/43 tests passing
- [x] Structured JSON logging
- [x] 1-command Docker deploy
- [ ] Rate limiting on webhook endpoint
- [ ] Log aggregator (Loki / CloudWatch)
- [ ] ENVIRONMENT=production + disable `/docs`
