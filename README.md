# TANTRA Decision Intelligence

## Overview

This repository implements a deterministic Decision Intelligence capability for the BHIV TANTRA ecosystem. It evaluates rule-driven decisions within a defined authority boundary, emits governance metadata, persists provenance, and exposes runtime health and telemetry contracts.

## Current status

This project is in a validated staging-ready state with corrected evidence semantics:

- governance enforcement logic is preserved in production configuration
- fallback and degraded states are explicitly classified as non-success outcomes
- the service keeps deterministic execution and governance checksum behavior
- the frontend executive dashboard compiles successfully in production mode

> Important: the repository contains resilience and fallback evidence, but it is not yet a live production integration certification against reachable BHIV ecosystem services.

## Runtime components

- Backend: FastAPI service in `backend/`
- Frontend dashboard: Vite + React + TypeScript in `frontend/`
- Review evidence: `review_packets/`
- Config and architecture notes: `docs/`

## Local setup

### Backend

```bash
cd backend
python -m venv .venv
. .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
python run.py
```

### Frontend

```bash
cd frontend
npm install
npm run build
npm run dev
```

## Core verification

The repository’s governance and status-semantics checks are validated by:

```bash
cd backend
..\.venv\Scripts\python.exe -m pytest tests/test_review_fixes.py -q
```

Verified result at the time of this write-up:

- 3 passed in 0.49s

## Governance and evidence model

The implementation distinguishes the following states explicitly:

- SUCCESS
- DEGRADED
- FALLBACK
- ATTEMPTED
- FAILED

This is enforced in the status logic and is documented in:

- `backend/app/services/decision_service.py`
- `backend/app/schemas/__init__.py`
- `docs/integration-evidence-delta.md`

## Known limitation

The project remains dependent on actual reachable BHIV service endpoints to prove live ecosystem integration. Until those services are reachable, the evidence should be considered resilient staging validation rather than final ecosystem certification.

## Review and handover materials

- `docs/architecture.md`
- `docs/deployment.md`
- `docs/operations.md`
- `docs/handoff.md`
- `review_packets/REVIEW_PACKET.md`
- `docs/integration-evidence-delta.md`
