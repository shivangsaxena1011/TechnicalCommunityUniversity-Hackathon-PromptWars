# MEDISIGHT AI

**Predictive Last-Mile Healthcare Supply-Chain Intelligence, FEFO Expiry Prevention & MILP Redistribution Platform**

> *"See shortages before they happen. Move medicines before they're wasted."*

[![Live App](https://img.shields.io/badge/Live%20Demo-Vercel%20%2B%20Render-059669?style=flat-square&logo=vercel)](https://technical-community-university-hack.vercel.app/)
[![Hackathon](https://img.shields.io/badge/Hackathon-PromptWars%20%C3%97%20TCU-blue?style=flat-square)](https://hack2skill.com/event/promptwars-x-technicalcommunityuniversity)
[![Backend](https://img.shields.io/badge/Backend-FastAPI%20%7C%20SQLite%20WAL%20%7C%20SciPy%20MILP-059669?style=flat-square)](backend/app/main.py)
[![Frontend](https://img.shields.io/badge/Frontend-React%2018%20%7C%20TypeScript%20%7C%20Tailwind%20CSS-0284c7?style=flat-square)](frontend/src/App.tsx)
[![Security](https://img.shields.io/badge/Security-PBKDF2%20%7C%20RBAC%20%7C%20SHA--256%20Idempotency-7c3aed?style=flat-square)](backend/app/auth.py)

---

## Live Deployment

- **Live Web Application:** [https://technical-community-university-hack.vercel.app/](https://technical-community-university-hack.vercel.app/)
- **Hosting Architecture:** React + Vite frontend on **Vercel** with `/api/v1/*` proxying to the FastAPI + SciPy MILP backend on **Render**.
- **Judge Quick Access:** The 3D Login Console includes **1-Click Quick Role Access (Demo)** buttons (`Regional Admin`, `Logistics Operator`, `Pharmacy Officer`, and `Compliance Auditor`) plus pre-filled credentials for instant evaluation without manual setup. *(Note: On Render's free tier, allow ~30–50 seconds for initial wake-up if the backend has been idle.)*

---

## Hackathon & Organizer

Built for **PromptWars × Technical Community University (TCU)** — *"One Prompt. One Challenge. Infinite Possibilities."*

- **Organizers:** **Technical Community University (TCU)** in collaboration with **Hack2skill** (December 2026 · Virtual Edition).
- **Challenge Focus:** An AI-powered engineering hackathon emphasizing end-to-end execution, real-world problem alignment, code quality, security, efficiency, testing, and inclusive accessibility.

---

## Problem & Solution

### The Problem
Last-mile public health supply chains routinely suffer from a costly dual failure: **critical medicines expire unused in overstocked clinics while nearby facilities face life-threatening stockouts**. Existing spreadsheets and static ERP tools lack probabilistic demand modeling, batch-level expiry visibility, cold-chain capacity enforcement, and auditable inter-facility transfer governance.

### The Solution
**MEDISIGHT AI** unifies predictive forecasting, mathematical optimization, and transactional inventory governance in one platform:
1. **Probabilistic Demand Forecasting** — Combines Syntetos–Boylan Approximation (SBA), Exponentially Weighted Moving Average (EWMA), and `RidgeCV` regression with 500-path block bootstrap uncertainty bands (`P10` / `P50` / `P90`).
2. **Batch-Level FEFO Expiry Intelligence** — Models unified First-Expired, First-Out (FEFO) burn across existing and scheduled replenishment lots with deterministic tie-breaking and cumulative-ceiling physical demand schedules.
3. **3-Stage Lexicographic MILP Redistribution** — Uses `scipy.optimize.milp` (HiGHS solver) to minimize unmet clinical demand first, maximize expiry rescue second, and minimize transfer/holding cost third—subject to cold-chain compatibility, donor surplus, and destination mL storage capacity.
4. **Transactional & Regulatory Integrity** — Enforces serialized SQLite `BEGIN IMMEDIATE` transactions (WAL mode), mutually exclusive 8-bucket transfer accounting, immutable batch storage-volume snapshots (`mL`), server-side RBAC, SHA-256 payload idempotency, and two-person quarantine disposal governance.
5. **Interactive 3D Auth, Digital Twin & What-If Crisis Simulator** — Features a 3D animated supply-network login experience, mobile-responsive navigation, a live Leaflet Digital Twin map, an immutable Audit Trail view, and real-time disruption injection (`DEMAND_SPIKE`, `SUPPLIER_DELAY`, `FACILITY_OUTAGE`, `BATCH_EXPIRY_ACCELERATION`, `MULTI_FACILITY_SHORTAGE`, `ROUTE_DISRUPTION`).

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
    │   ├── pages/                     # 10 operational & analytical screens
    │   ├── types/medisight.ts         # Shared TypeScript domain contracts
    │   └── App.tsx                    # Responsive shell, mobile drawer, RBAC, theme
    ├── index.html
    ├── vercel.json                    # Vercel API proxy & SPA rewrite rules
    └── package.json
```

---

## Verification

- **Backend Test Suite:** `19 passed` via `pytest -v` covering forecasting, FEFO, MILP redistribution, procurement, RBAC, lifecycle state transitions, login authentication, CSP/security headers, unique per-user salts, input validation, and session revocation.
- **Frontend Test Suite:** `6 passed` via `vitest run` covering API client Bearer token handling, 3D Login demo/error flows, Executive Center KPI navigation, and Inventory search filtering.
- **Frontend Type Safety:** Zero errors and zero `any` types under `tsc -b --noEmit` (`strict: true`).
- **Live Deployment & Mobile QA:** Verified end-to-end on [https://technical-community-university-hack.vercel.app/](https://technical-community-university-hack.vercel.app/) (3D login, demo RBAC, all 11 API endpoints, Leaflet Digital Twin, and What-If Simulator) with `0` console errors and `0` failed requests, plus mobile viewport (`375×812`) drawer and overflow checks.
