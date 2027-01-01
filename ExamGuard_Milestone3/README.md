# ExamGuard — Complete Milestone 1–3 Package

**Smart Examination Monitoring Platform with Integrity Analysis & Reporting System**

This package consolidates the original ExamGuard application with the Milestone 3 scoring, analytics, and AI integrity-report modules. Existing candidate, invigilator, administrator, authentication, examination, answer-saving, monitoring, and SQLite workflows are retained.

## Included functionality

### Milestone 1 — Foundation
- Candidate/staff registration and authentication.
- Examination creation, publishing, management, and MCQ question workflows.
- Candidate examination sessions, answer saving, pause/resume, and submission.
- SQLite persistence and registration photo capture.

### Milestone 2 — Monitoring and detection
- OpenCV Haar Cascade face-presence checks (presence only; no identity recognition or liveness detection).
- Timestamped face-present/face-absent and browser activity events.
- Tab-switch, focus-loss, page-leave, fullscreen-exit, and interaction logging.
- Configurable rule-based suspicious-event detection and alert storage.
- Invigilator live monitoring, candidate history, and event timelines.

### Milestone 3 — Integrity intelligence
- Pandas-based session feature processing and weighted integrity scoring.
- Normalized scores from 0–100 and Low / Medium / High risk labels.
- Face-presence ratio calculation where webcam samples are available.
- Integrity score distribution and event-frequency heatmaps.
- Scikit-learn K-Means session clustering and examination-cohort risk profiling.
- LangChain-based evidence-grounded AI integrity report agent.
- AI report persistence in SQLite and report views in the invigilator dashboard.
- Analytics panels in administrator and invigilator dashboards.

## Project structure

```text
ExamGuard/
├── backend/
│   ├── analytics/
│   ├── report_agent/
│   ├── routers/
│   ├── tests/
│   ├── uploads/
│   ├── main.py
│   ├── models.py
│   ├── database.py
│   ├── requirements.txt
│   ├── examguard.db
│   └── .env.example
├── frontend/
├── Architecture Diagrams/
├── MILESTONE3_GUIDE.md
├── run_demo.py
├── SETUP_ONCE.bat
├── START_DEMO.bat
└── README.md
```

## Windows setup

1. Extract the ZIP to a short path, for example `C:\ExamGuard`.
2. Ensure Python 3.11 or newer is installed and available on PATH.
3. Double-click `SETUP_ONCE.bat`. This creates `backend\.venv`, installs dependencies, and creates a local `backend\.env` secret key.
4. After setup completes, double-click `START_DEMO.bat`.
5. The launcher automatically finds free ports, writes the matching frontend API configuration, starts both servers, checks that the registration page and API respond, and opens the registration page.
6. Keep the launcher window open. It prints the actual frontend and API URLs. Press Ctrl+C in that window to stop both servers.

Open the frontend through localhost (not by opening HTML files directly) and allow camera permission when prompted.

## Optional real LLM provider

The report agent runs in evidence-based template fallback mode by default (`AI_REPORT_PROVIDER=none`); it does not require an API key for this mode. To use a hosted LLM, install the matching LangChain provider adapter and configure its provider/model/API key in `backend\.env`. Example:

```env
AI_REPORT_PROVIDER=openai
AI_REPORT_MODEL=gpt-4o-mini
OPENAI_API_KEY=your_api_key
AI_REPORT_AUTO_GENERATE=true
```

Install the provider adapter with `pip install langchain-openai`. Never share or commit `.env` or API keys.

## Milestone 3 endpoints

- `GET /analytics/summary`
- `GET /analytics/integrity-distribution`
- `GET /analytics/event-frequency`
- `GET /analytics/session-clusters`
- `GET /analytics/cohort-risk`
- `GET /analytics/charts/integrity-distribution`
- `GET /analytics/charts/event-frequency`
- `GET /analytics/charts/session-clusters`
- `GET /analytics/charts/cohort-risk`
- `GET /reports/sessions/{session_id}`
- `POST /reports/sessions/{session_id}/generate`

## Tests

From a terminal in `backend` after setup:

```cmd
.venv\Scripts\activate
python -m pytest -q tests
```

The full report-agent test file imports `langchain-core`, which is included in `requirements.txt`. If dependency installation is incomplete or blocked, that test file cannot be collected. Do not treat a partial test run as a full-suite pass.

## Important limitations and interpretation

- Haar Cascade checks face presence only; it does not verify identity or liveness. Lighting, camera framing, and device quality affect results.
- Webcam monitoring uses sampled frames, so absence intervals are approximate between samples.
- Browser monitoring can only observe events exposed by the browser and examination page.
- Analytics score weights and cohort thresholds are configurable provisional indicators, not an official academic-integrity standard.
- K-Means clusters describe behavioural patterns; they are not misconduct labels.
- AI reports summarize recorded evidence and do not independently determine misconduct. Final decisions remain with human invigilators.
- A real LLM-generated narrative requires a configured provider and valid API key; the default template mode is deterministic and does not call an external LLM.

\n## Optional integrations\n\n- Google sign-in is optional. Install `google-auth` if you want to enable it.\n- Password-reset email is optional. Install `resend` and configure the Resend credentials in `backend\\.env`.\n- A hosted LLM provider is optional; the evidence-based report template fallback works without a provider API key.\n