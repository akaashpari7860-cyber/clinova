# How Clinova Works (Simple Guide)

> **Prototype - fake data - not for real medical use**

Clinova is a web application that helps fake ambulance teams and hospitals in Chennai coordinate emergency patients quickly, safely, and transparently.

## 1. System Architecture (3 Simple Parts)

```
Browser (HTML / CSS / JS + Leaflet Map)
        │  HTTPS JSON requests (with user login token)
        ▼
FastAPI Server (Python)
  • Input validation (rejects impossible vitals/values)
  • NEWS2 scoring (deterministic code, never AI)
  • Hospital matching & blood compatibility (deterministic code)
  • Shadow Mode ICU shortage counter (real counts only)
  • Low blood & medicine stock alerts
  • Safe AI handover draft (Gemini free tier + plain template fallback)
  • Sliding-window rate limiter & audit logger
        │  User JWT passed on every query
        ▼
Supabase (PostgreSQL + Auth + Row Level Security)
  • Stores hospitals, beds, blood, medicines, doctors, cases, requests,
    timeline events, history, nurse notes, discharge summaries, audit logs
  • Atomic booking RPC locks rows (FOR UPDATE) to prevent double booking
  • Row Level Security (RLS) enforces role & hospital isolation in SQL
```

## 2. Deterministic Clinical & Routing Rules (Never AI)
- **NEWS2 Severity Score (`backend/news2.py`):**
  - Calculates points from breathing rate, SpO2, oxygen use, systolic BP, heart rate, alertness, and temperature.
  - Score `0–4` = Low, `5–6` = Medium, `7+` = High. Any single parameter scoring `3` raises the level to at least Medium.
  - Patients under age 16 or pregnant are always marked **"needs manual assessment"** and treated as **High**.
  - Missing vitals can never produce a **Low** result.
  - Staff can raise severity with a reason, never lower it.
- **Hospital Choice (`backend/matching.py`):**
  1. Removes hospitals missing the needed specialist, bed (`ICU` for High, `Trauma` otherwise), or compatible red blood cells (when bleeding).
  2. Ranks qualifying hospitals by **travel time first** (OSRM public demo server, or straight-line distance labelled `"estimate"` if OSRM is unavailable), then by **available capacity**.
  3. If no hospital qualifies, shows a loud warning to call the **Control Room (108)**.
- **Atomic Booking (`sql/06_atomic_booking.sql`):**
  - Accepting a request locks the hospital, blood, and doctor rows in one transaction so two patients can never reserve the same bed, blood unit, or specialist.
  - Unanswered requests automatically escalate to the next qualifying hospital after **2 minutes**.
  - Cancelling or discharging releases all reserved resources and frees the Bed Map tile.
- **Live Re-routing & Shadow Mode (`backend/shadow_mode.py`):**
  - If a hospital becomes full, Clinova releases its reservation, picks the next qualifying hospital, and alerts staff.
  - Shadow Mode compares **real free ICU beds** against **real incoming High-severity cases** — no invented time predictions.
- **Safe AI Handover (`backend/ai_handover.py`):**
  - Sends **only** injury and vitals to Gemini (never patient names, emails, or phone numbers).
  - Always labelled `"AI draft, not a diagnosis"`.
  - Blocks any medicine names or dosage patterns automatically.
  - Shows stored allergy warnings directly from the database.
  - Falls back cleanly to a plain handover template if Gemini fails or has no key.

## 3. Five User Roles (Enforced in Server AND Database RLS)
| Role | What They Can Do |
|---|---|
| **Ambulance Staff** | Create cases, enter vitals, view chosen hospital, alerts, queue, live map, and mass accident mode. |
| **Doctor** | See **only their own hospital's** requests and cases, Accept/Reject bookings, view/add history & nurse notes, write discharge summaries. |
| **Hospital Admin** | Update **only their own hospital's** beds, ORs, ventilators, blood, medicines, doctors, equipment; simulate hospital full; link patient logins; view own audit logs. |
| **Super Admin** | Manage all hospitals and staff accounts, link patients, view all audit logs. |
| **Patient** | Public sign-up creates `patient` only. Sees **only their own** linked emergency record, care timeline, read-only history, and discharge summary. |
