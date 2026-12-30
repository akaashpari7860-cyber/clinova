# Clinova — Emergency & Trauma Coordination Platform (Prototype)

> **Prototype - fake data - not for real medical use**

Clinova is a student prototype for coordinating ambulances and hospitals in Chennai using fake data only.

## Current Progress
- **Phase 1 (Complete):** Project setup, Supabase Postgres schema + Row Level Security, 5 fake Chennai hospitals seed data, role-based logins, live capacity dashboard (ICU beds, trauma beds, operating rooms, ventilators), hospital resource updates, super admin user/hospital management, and patient login linking + My Care timeline.
- **Phase 2 (Complete):** New public home page (`/`) with light background, one strong blue accent, original 3D-style Clinova SVG graphic, responsive layout, gentle animation, and matching theme across all pages (`index.html`, `login.html`, `dashboard.html`, `admin.html`, `patient.html`).
- **Phase 3 (Complete):** Ambulance intake form (`/ambulance.html`) for patient info, injury, allergies, blood group, Chennai pickup location/GPS, and vitals, rejecting impossible values and recording the initial `INTAKE` event in the timeline.
- **Phase 4 (Complete):** Deterministic Python NEWS2 severity scoring (never AI), age 16+ & pregnancy manual-assessment rule, missing-vitals no-Low rule, single-parameter 3 rule, raise-only staff override, and `TRIAGE` / `TRIAGE_OVERRIDE` timeline events.
- **Phase 5 (Complete):** Deterministic hospital matching by code (filters out hospitals lacking specialist, ICU/trauma bed, or compatible red blood cells; ranks by OSRM travel time with straight-line `"estimate"` fallback, then capacity), clear pick reason or loud control-room warning, and full `BED` / `BLOOD` / `DOCTOR` / `ROUTING` event timeline.
- **Phase 6 (Complete):** Hospital booking requests, Doctor Accept/Reject (own hospital only), single-transaction atomic booking of bed + compatible blood + specialist doctor (no double booking), 2-minute timeout auto-escalation to next hospital, and atomic resource release on cancel or discharge.
- **Phase 7 (Complete):** Real-count ICU shortage warning (**Shadow Mode**, no made-up time predictions), live automatic re-routing when a hospital becomes full (releases old booking, picks next hospital, alerts staff), and an admin **"Simulate hospital full"** demo button.
- **Phase 8 (Complete):** Safe AI handover draft using Gemini free tier (`GEMINI_MODEL` from `.env`) from injury + vitals only (no names/phones sent to AI, no medicines/doses, labelled `"AI draft, not a diagnosis"`), deterministic allergy warnings from stored data, and plain template fallback if AI fails.
- **Phase 9 (Complete):** Live Leaflet + OpenStreetMap route map (`/map.html`) with OSRM road route + straight-line `"estimate"` fallback, live alerts & Shadow Mode panel, and **Mass Accident Mode** spreading 20 fake Chennai patients (most serious first) across hospitals.
- **Phase 10 (Complete):** Visual **Bed Map** (`/beds.html`) showing individual ICU & Trauma beds as **free**, **booked**, or **cleaning**, with own-hospital status controls that automatically sync live hospital free-bed counts.
- **Phase 11 (Complete):** **Patient History Page** (`/history.html`) showing past visits, allergies, and recorded medicines — editable by authorized staff (own hospital for doctors/admins) and read-only for linked patients viewing their own record.
- **Phase 12 (Complete):** **Emergency Queue** (`/queue.html`) sorted strictly by priority (**High → Medium → Low**, then NEWS2 score, then earliest arrival), with live hospital/priority filters and **Mark Arrived** control.
- **Phase 13 (Complete):** **Nurse Handover Notes** (`/notes.html`) for structured shift/transfer notes and "watch next" items (staff only, scoped by hospital + RLS, logged to event timeline).
- **Phase 14 (Complete):** **Discharge Summary** (`/discharge.html`) that records outcome, care summary, and follow-up instructions, closes the case, **automatically frees the booked bed and reserved resources**, and displays the summary in the Patient's My Care portal.
- **Phase 15 (Complete):** **Low Blood & Medicine Stock Alerts** (`/stock.html` + Dashboard alert banner) flagging out-of-stock (0 units) and low blood (&le; 2 units) or low emergency medicine supplies (&le; minimum threshold), with role-scoped restock controls for Hospital Admins (own hospital) and Super Admins.
- **Phase 16 (Complete):** **Safety, Audit Log & Full Tests** — records views and changes to `audit_logs` with an Admin Console Audit Log viewer, adds sliding-window rate limiting (`429` + `Retry-After`), friendly error handlers, live `"Last updated"` times, a Manual Fallback (108) guide, and a comprehensive regression test suite covering NEWS2 boundaries, all 9 blood groups, double-booking concurrency, and all 5 roles.
- **Phase 17 (Complete):** **Deploy on Render Free & Docs** — adds `render.yaml` free-tier Blueprint, step-by-step live demo script (`docs/DEMO_SCRIPT.md`), simple architecture guide (`docs/HOW_IT_WORKS.md`), and honest limitations & real-world requirements guide (`docs/LIMITATIONS_AND_REAL_USE.md`).

## Documentation
- [Live Demo Script](docs/DEMO_SCRIPT.md) — 5-minute presentation walkthrough (accident arrives → hospital picked → hospital full → auto re-route → doctor accepts)
- [How Clinova Works](docs/HOW_IT_WORKS.md) — plain-English overview of architecture, NEWS2, blood matching, atomic booking, and roles
- [Limitations & What Is Needed Before Real Use](docs/LIMITATIONS_AND_REAL_USE.md) — honest prototype limits and clinical/legal/security checklist

## Planned Order
1. Setup, SQL + RLS, Chennai seed, Login, Capacity Dashboard, Patient Portal *(Done)*
2. Public Home Page & Clean Blue Design *(Done)*
3. Ambulance Intake Form *(Done)*
4. NEWS2 Severity Score *(Done)*
5. Hospital Choice & Event Timeline *(Done)*
6. Request, Accept/Reject & Atomic Booking *(Done)*
7. Live Re-routing & ICU Shortage ("Shadow Mode") *(Done)*
8. Safe AI Handover Draft *(Done)*
9. Live Map, Alerts & Mass Accident Mode *(Done)*
10. Bed Map (free, booked, cleaning) *(Done)*
11. Patient History Page (visits, allergies, medicines) *(Done)*
12. Emergency Queue (sorted by priority) *(Done)*
13. Nurse Handover Notes *(Done)*
14. Discharge Summary (frees the bed) *(Done)*
15. Low Blood & Medicine Stock Alerts *(Done)*
16. Safety, Audit Log & Full Tests *(Done)*
17. Deploy on Render Free & Docs *(Done)*

## Tech Stack (100% Free Tier)
- **Backend:** Python + FastAPI
- **Database & Auth:** Supabase (Postgres, Auth, Row Level Security)
- **Frontend:** Plain HTML, CSS, JavaScript (served by FastAPI)

## How to Run Locally (Windows PowerShell)

### 1. Set up Python environment
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure `.env` (for Real Supabase Mode)
1. Copy `.env.example` to `.env`:
   ```powershell
   Copy-Item .env.example .env
   ```
2. Open `.env` and fill in your free Supabase keys (`SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`).
3. Keep `CLINOVA_DEMO_MODE=false`.
4. Never commit `.env` to git and never paste secret keys into chat.

### 3. Run SQL files in Supabase (in order)
Open your Supabase project → **SQL Editor**, and run these files in order:
1. `sql/01_schema.sql`
2. `sql/02_rls.sql`
3. `sql/03_seed_chennai.sql`
4. `sql/06_atomic_booking.sql` (atomic bed/blood/doctor booking and release RPCs)
5. `sql/07_bed_map.sql` (individual ICU/trauma bed map table, RLS, and seed)
6. `sql/08_patient_history.sql` (patient visits, allergies, and medicines history table, RLS, and seed)
7. `sql/09_nurse_notes.sql` (staff-only nurse handover notes table, RLS, and seed)
8. `sql/10_discharge_summaries.sql` (discharge summaries table and RLS)
9. `sql/11_medicine_stock.sql` (emergency medicine & supplies stock table, RLS, and Chennai demo seed)
10. Sign up once on `/login.html` (this creates a `patient` account), then run `sql/04_bootstrap_super_admin.sql` (with your email) to promote yourself to `super_admin`.

### 4. Start the website
```powershell
.\.venv\Scripts\uvicorn.exe backend.main:app --reload --port 8000
```
- Public Home Page: **http://127.0.0.1:8000/**
- Sign In / Patient Sign Up: **http://127.0.0.1:8000/login.html**

### Optional: Quick Offline Demo Mode (No Supabase Needed Yet)
```powershell
$env:CLINOVA_DEMO_MODE="true"
.\.venv\Scripts\uvicorn.exe backend.main:app --port 8000
```
Demo password for all fake demo buttons on `/login.html`: `DemoPass123!`.

## Run Automated Tests
```powershell
.\.venv\Scripts\pytest.exe -v
```

## Deploy Free on Render (No Credit Card Needed for Free Web Service)
1. Make sure all your SQL files (`01` through `11` + `04_bootstrap_super_admin.sql`) have already run in your free Supabase project.
2. Push your latest Clinova code to your private GitHub repo (`.env` is ignored by `.gitignore` and never pushed).
3. Go to **https://render.com** and sign in with your GitHub account.
4. Click **New +** → **Blueprint** (or **Web Service**) and select your private `clinova` repository.
   - Render automatically reads `render.yaml` (`plan: free`, `pip install -r requirements.txt`, `uvicorn backend.main:app --host 0.0.0.0 --port $PORT`, health check `/api/health`).
5. In Render's **Environment** settings, paste your own keys (never share them in chat):
   - `SUPABASE_URL`
   - `SUPABASE_ANON_KEY`
   - `SUPABASE_SERVICE_ROLE_KEY`
   - `GEMINI_API_KEY` *(optional — if blank, Clinova safely uses the plain handover template)*
   - Keep `APP_ENV=production`, `CLINOVA_DEMO_MODE=false`, `GEMINI_MODEL=gemini-3.5-flash-lite`, `OSRM_BASE_URL=https://router.project-osrm.org`.
6. Click **Create Web Service** / **Apply**. Wait 2–3 minutes for the build to finish.
7. Open `https://<your-service>.onrender.com/api/health` to confirm `{"status": "ok", "mode": "supabase"}`, then open `https://<your-service>.onrender.com/` to test the live site.
   - *Note:* Render's free tier sleeps after ~15 minutes of inactivity and takes ~30–50 seconds to wake up on the first visit. Open it 1 minute before any demo.
