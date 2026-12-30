# Clinova Limitations & What Is Needed Before Real Medical Use

> **Prototype - fake data - not for real medical use**

Clinova is an educational student prototype built to learn web engineering, database security, and emergency workflow design. **It must NOT be used for real patients or real emergencies.**

## 1. Current Prototype Limitations
1. **Fake Data Only:** All 5 Chennai hospitals, phone numbers, blood units, medicines, doctors, and patient records are made-up demo data.
2. **Free Hosting Sleep & Limits:**
   - Render Free Web Services spin down after ~15 minutes of inactivity and take ~30–50 seconds to wake up.
   - Free tiers (Render, Supabase, Gemini) have strict request and quota limits and offer no uptime guarantee (SLA).
3. **Travel Time Is Approximate:**
   - OSRM's public demo server is for testing only, has no real-time Chennai traffic or road-closure data, and can rate-limit or go offline.
   - The fallback straight-line `"estimate"` ignores road layouts and traffic completely.
4. **Simplified Clinical Logic:**
   - NEWS2 here uses Scale 1 SpO2 only (not Scale 2 for hypercapnic respiratory failure) and does not replace trained clinical judgement or pediatric PEWS / obstetric MEOWS scores.
   - Blood matching checks ABO/Rh red-cell groups only, not cross-matching, antibodies, platelets, or plasma.
   - Specialist matching uses basic injury-to-specialty rules rather than full multi-trauma protocols.
5. **No Live Hardware or Radio Integration:**
   - Ambulance GPS is entered/selected manually rather than streamed from certified vehicle telemetry.
   - Hospital bed/blood/medicine counts rely on manual updates, not live Hospital Information System (HIS) feeds.
6. **Single-Process In-Memory Rate Limiter:**
   - Rate-limit counters live in Python memory and reset when the server restarts (a multi-server setup would need Redis).

## 2. What Is Required Before Any Real-World Medical Deployment
1. **Clinical & Regulatory Approval:**
   - Review and sign-off by licensed emergency physicians, trauma directors, and hospital administrators.
   - Compliance with national medical software / Clinical Decision Support regulations (e.g., CDSCO in India, ISO 13485 / IEC 62304).
2. **Health Data Privacy & Legal Compliance:**
   - Full compliance with India's **DPDP Act** and healthcare data standards (ABDM / DISHA), plus HIPAA/GDPR where applicable.
   - Signed Data Processing Agreements (DPAs) with cloud and AI vendors, end-to-end encryption, strict data retention policies, and formal consent workflows.
3. **Enterprise Infrastructure & Reliability:**
   - Paid, high-availability, multi-zone hosting with 99.9%+ SLA, automated backups, disaster recovery, and 24/7 on-call monitoring.
   - Dedicated routing engine with live traffic data instead of OSRM's public demo server.
   - Distributed rate limiting (Redis) and Web Application Firewall (WAF).
4. **Independent Security Audit:**
   - Professional penetration testing, formal RLS and authentication audit, MFA (two-factor login) for all clinical staff, and tamper-evident external audit log archiving.
5. **Real Hospital & 108 Integration:**
   - Direct HL7/FHIR integration with hospital EHR/HIS, blood bank inventory systems, and state 108 ambulance dispatch (CAD) systems.
   - SMS / voice / radio alerting and regular offline manual fallback drills for all staff.
