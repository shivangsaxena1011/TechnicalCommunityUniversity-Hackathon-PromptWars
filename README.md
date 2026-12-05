# MEDISIGHT AI

**Predictive Last-Mile Healthcare Supply-Chain Intelligence, FEFO Expiry Prevention & MILP Redistribution Platform**

> *"See shortages before they happen. Move medicines before they're wasted."*

[![Hackathon](https://img.shields.io/badge/Hackathon-PromptWars%20%C3%97%20TCU-blue?style=flat-square)](https://hack2skill.com/event/promptwars-x-technicalcommunityuniversity)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20%7C%20SQLite%20WAL%20%7C%20SciPy%20MILP-059669?style=flat-square)](backend/app/main.py)
[![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%7C%20TypeScript%20%7C%20Tailwind%20CSS-0284c7?style=flat-square)](frontend/src/App.tsx)
[![Security](https://img.shields.io/badge/Security-PBKDF2%20%7C%20RBAC%20%7C%20SHA--256%20Idempotency-7c3aed?style=flat-square)](backend/app/auth.py)

---

## Hackathon Context

Built for **PromptWars × Technical Community University (TCU)**, hosted on **Hack2skill** (December 2026 · Virtual Edition).

- **Event:** PromptWars × TCU — *"One Prompt. One Challenge. Infinite Possibilities."*
- **Format:** AI-powered vibe coding hackathon focused on rapid, high-craft engineering, functional completeness, security, efficiency, accessibility, and real-world problem alignment.
- **Submission Focus:** End-to-end production-grade architecture combining operations research, probabilistic forecasting, transactional database integrity, and an accessible clinical-operations dashboard.

---

## Problem Statement & Solution

Last-mile public health networks routinely suffer from a dual failure mode: **life-saving medicines expire unused at overstocked clinics while nearby facilities face critical stockouts**.

**MEDISIGHT AI** resolves both failures simultaneously by unifying:
1. **Probabilistic Demand Forecasting** — Combines Syntetos–Boylan Approximation (SBA), Exponentially Weighted Moving Average (EWMA), and `RidgeCV` regression with 500-path block bootstrap uncertainty bands (`P10` / `P50` / `P90`).
2. **Batch-Level FEFO Expiry Intelligence** — Models unified First-Expired, First-Out (FEFO) burn across existing and scheduled replenishment lots with deterministic tie-breaking and cumulative-ceiling physical demand schedules.
3. **3-Stage Lexicographic MILP Redistribution** — Uses `scipy.optimize.milp` (HiGHS solver) to minimize unmet clinical demand first, maximize expiry rescue second, and minimize transfer/holding cost third—subject to cold-chain compatibility, donor surplus, and destination mL storage capacity.
4. **Transactional & Regulatory Integrity** — Enforces serialized SQLite `BEGIN IMMEDIATE` transactions (WAL mode), mutually exclusive 8-bucket transfer accounting, immutable batch storage-volume snapshots (`mL`), server-side RBAC, SHA-256 payload idempotency, and two-person quarantine disposal governance.
5. **Interactive Digital Twin & What-If Crisis Simulator** — Live Leaflet network map and real-time disruption injection (`DEMAND_SPIKE`, `SUPPLIER_DELAY`, `FACILITY_OUTAGE`, `BATCH_EXPIRY_ACCELERATION`, `MULTI_FACILITY_SHORTAGE`, `ROUTE_DISRUPTION`) with before/after KPI and financial impact comparison.

---

## System Architecture

```text
┌───────────────────────────────────────────────────────────────────────────┐
│                        React 18 + TypeScript UI                           │
│  Executive Center · Inventory · Predictive · Expiry · Redistribution      │
│  Procurement · Leaflet Digital Twin · Decision Traces · What-If Simulator │
└─────────────────────────────────────┬─────────────────────────────────────┘
                                      │ REST + Bearer Session Auth
┌─────────────────────────────────────▼─────────────────────────────────────┐
│                        FastAPI Application Layer                          │
│  Security Headers · Strict CORS · Pydantic Bounds · RBAC · Idempotency    │
├─────────────────────────────────────┬─────────────────────────────────────┤
│        Intelligence Engines         │        Transactional Services       │
│  • forecasting.py (SBA/EWMA/Ridge)  │  • transfer_lifecycle.py (8-bucket) │
│  • expiry.py (Unified FEFO)         │  • return_expiry_service.py         │
│  • redistribution.py (3-Stage MILP) │  • auth.py (PBKDF2 + SHA-256)       │
│  • risk_scoring.py & procurement.py │                                     │
│  • decision_intel.py & impact.py    │                                     │
└─────────────────────────────────────┬─────────────────────────────────────┘
                                      │ BEGIN IMMEDIATE (WAL + Indexes)
┌─────────────────────────────────────▼─────────────────────────────────────┐
│                   SQLite Relational & Capacity Ledger                     │
│  14+ Normalized Tables · Integer Quanta & mL Volumes · Audit Trail        │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## Engineering Pillars

| Evaluation Focus | Implementation Highlights |
| :--- | :--- |
| **Code Quality** | Modular domain separation (`engines/`, `services/`, `seed/`, `pages/`, `components/`), strict TypeScript types, and zero-N+1 query aggregation. |
| **Security** | PBKDF2-HMAC-SHA256 (600,000 iterations) password hashing, server-side Bearer session tokens with revocation, RBAC across 5 roles, SHA-256 idempotency conflict detection (`409`), strict Pydantic input bounds (`422`), explicit CORS origins, and HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, `Cache-Control: no-store`). |
| **Efficiency** | SQLite WAL mode with indexed foreign keys, O(1) hash-indexed dashboard/expiry/proposal lookups, and time-bounded HiGHS MILP optimization. |
| **Testing** | Automated `pytest` suite covering forecasting censorship/SBA, FEFO tie-breaking, 3-stage MILP constraints, MOQ/pack-size rounding, RBAC, partial receipts, returns, expiry redirection, two-person disposal, security headers, and session revocation, paired with `tsc -b --noEmit` static verification. |
| **Accessibility** | Semantic landmarks (`<header>`, `<nav>`, `<main>`, `<aside>`), keyboard skip-to-content link, `aria-current="page"`, `aria-live="polite"` alerts, labeled form controls, `scope="col"` table headers, and visible focus rings (`focus-visible`). |
| **Problem Alignment** | Directly addresses last-mile medicine stockouts and preventable expiry waste with clinical criticality weighting, cold-chain constraints, and auditable decision traces. |

---

## Repository Structure

```text
├── backend/
│   ├── app/
│   │   ├── config.py                  # Weights, RBAC matrix, environment config
│   │   ├── database.py                # 14+ entity schema, WAL pragmas, indexes
│   │   ├── auth.py                    # PBKDF2, Bearer sessions, RBAC, audit logs
│   │   ├── main.py                    # FastAPI routes, security middleware, DTOs
│   │   ├── engines/                   # Forecasting, FEFO, MILP, risk, procurement, impact
│   │   ├── services/                  # Atomic transfer, return, expiry & disposal flows
│   │   └── seed/                      # Canonical multi-facility healthcare scenario
│   ├── tests/                         # Unit, integration, RBAC & security tests
│   └── requirements.txt
└── frontend/
    ├── src/
    │   ├── api/client.ts              # Typed API client with Bearer token handling
    │   ├── components/                # Leaflet Digital Twin & Recharts trajectory
    │   ├── pages/                     # 9 operational & analytical screens
    │   ├── types/medisight.ts         # Shared TypeScript domain contracts
    │   └── App.tsx                    # Accessible shell, RBAC role switcher, theme
    ├── index.html
    └── package.json
```

---

## Verification

- **Backend Test Suite:** `17 passed` via `pytest -v` covering forecasting, FEFO, MILP redistribution, procurement, RBAC, lifecycle state transitions, security headers, input validation, and session revocation.
- **Frontend Type Safety:** Zero errors under `tsc -b --noEmit`.
