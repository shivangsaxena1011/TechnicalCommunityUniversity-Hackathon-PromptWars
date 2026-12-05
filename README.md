# MEDISIGHT AI

> *See shortages before they happen. Move medicines before they're wasted.*

AI-powered last-mile healthcare supply-chain intelligence platform that predicts essential medicine stockouts, tracks batch-level FEFO expiry exposure, optimizes safe inter-facility redistribution via 3-stage lexicographic MILP, and provides an interactive Leaflet Digital Twin and What-If Crisis Simulator.

## Architecture
- **Backend (`backend/`):** Python 3.14, FastAPI, SQLite (`BEGIN IMMEDIATE` transactional ledger), NumPy, Pandas, SciPy (`scipy.optimize.milp` / HiGHS), scikit-learn.
- **Frontend (`frontend/`):** React 18, TypeScript, Vite, Tailwind CSS, Leaflet, Recharts.

## Quick Start

### 1. Backend
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

### 2. Frontend
```powershell
cd frontend
npm install
npm run dev
```

### 3. Run Tests
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```
