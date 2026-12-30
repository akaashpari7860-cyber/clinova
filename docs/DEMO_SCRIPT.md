# Clinova Live Demo Script (5-Minute Walkthrough)

> **Prototype - fake data - not for real medical use**

Use this step-by-step script when presenting Clinova in class, a hackathon, or a viva.

## Before You Present (2 Minutes Earlier)
1. If you are using **Render Free hosting**, open your live site URL once (`https://<your-app>.onrender.com/api/health`) 1 minute before starting so the free server wakes up.
2. Confirm you have these fake accounts ready (either in Supabase or in offline Demo Mode where the password is `DemoPass123!`):
   - **Ambulance Staff** (`ambulance@clinova.demo`)
   - **Hospital Admin** for Guindy (`hospadmin@clinova.demo`)
   - **Doctor** at the second hospital (or **Super Admin** `superadmin@clinova.demo`)
   - **Patient** (`patient@clinova.demo`)
3. Keep two browser windows (or one normal + one incognito window) so you can show Ambulance and Hospital views side by side.

---

## Core Demo Flow (Required 5-Step Story)

### Step 1 — Accident Patient Arrives (Ambulance Staff)
1. Log in as **Ambulance Staff** and open **New Ambulance Case** (`/ambulance.html`).
2. Fill in a **fake** Chennai road accident patient:
   - **Name:** `Karthik Demo (Fake)`
   - **Age:** `34`, **Sex:** `Male`
   - **Injury:** `Road Traffic Accident`
   - **Bleeding / Needs Blood:** Checked (`Yes`), **Blood Group:** `O+`
   - **Allergies:** `Penicillin`
   - **Location:** `Kathipara Junction, Guindy, Chennai` (`13.0076`, `80.2055`)
   - **Vitals:** Breathing `26`, SpO2 `90`, On Oxygen `Yes`, Systolic BP `88`, Heart Rate `132`, Alertness `Pain`, Temp `36.8°C`
3. Click **Create Case & Match Hospital**.
4. Point out on screen:
   - **NEWS2 score** is calculated by Python code (never AI) → **High** severity.
   - **Hospital Choice:** Clinova checks specialist, ICU bed, compatible red blood cells (`O+` or `O-`), and travel time (OSRM or `"estimate"` fallback).
   - **Pick Reason:** e.g. *"ICU free, trauma surgeon present, compatible blood available, ~X min away"* — likely **Guindy Trauma Care Center (Demo)**.
   - **Event Timeline:** Shows `INTAKE`, `TRIAGE`, `BED`, `BLOOD`, `DOCTOR`, and `ROUTING` steps clearly.

### Step 2 — Hospital Becomes Full (Hospital Admin)
1. In the second window, log in as **Hospital Admin** (Guindy) and open the **Dashboard** (`/dashboard.html`).
2. Point out the pending request for `Karthik Demo (Fake)` and the live capacity meters.
3. Click **Simulate hospital full** on **Guindy Trauma Care Center (Demo)**.

### Step 3 — App Automatically Switches Hospital (Live Re-routing)
1. Watch what happens immediately on the **Dashboard**:
   - Guindy's free beds drop to `0`.
   - **Shadow Mode** lights up with a real-count ICU shortage warning (zero made-up time predictions).
   - Any old Guindy reservation is released cleanly.
   - Clinova automatically picks the **next best qualifying Chennai hospital** (for example, **Adyar Metro Emergency Hospital (Demo)** or **T. Nagar General & Cardiac Center (Demo)**).
   - A **Live Re-route Alert** appears for staff and in the Ambulance screen.

### Step 4 — Doctor Approves at the New Hospital (Atomic Booking)
1. Log in as the **Doctor** at the newly chosen hospital (or **Super Admin**) on `/dashboard.html`.
2. In **Hospital Requests & Atomic Bookings**, find `Karthik Demo (Fake)` and click **Accept & Reserve**.
3. Point out:
   - In **one database transaction**, Clinova reserves 1 ICU bed, 1 unit of compatible blood, and 1 specialist doctor so two patients can never double-book the same resource.
   - Click **Handover** on the case to show the **AI Handover Draft** (`"AI draft, not a diagnosis"`, zero names/phones sent to AI, no medicines/doses, plus loud red **Penicillin Allergy Warning** from stored data).

### Step 5 — Quick Bonus Tour (1 Minute)
- **Live Map & Mass Accident Mode (`/map.html`):** Show routes on OpenStreetMap and click **Simulate Mass Accident (20 Fake Patients)** to show patients spread across Chennai hospitals (High severity first).
- **Emergency Queue (`/queue.html`):** Sorted High → Medium → Low, then NEWS2, then arrival time.
- **Bed Map (`/beds.html`) & Discharge (`/discharge.html`):** Write a Discharge Summary and show that the booked bed is freed automatically and the summary appears in the **Patient Portal (`/patient.html`)**.
- **Low Stock Alerts (`/stock.html`) & Audit Log (`/admin.html`):** Show low blood/medicine alerts and the recorded view/change audit trail.
