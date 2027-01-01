# Module 6 - AI Integrity Report Agent

## Install
    pip install -r requirements.txt            # adds langchain-core, langchain, langdetect
    pip install langchain-anthropic            # OR langchain-openai / langchain-google-genai / langchain-ollama

## Configure (backend/.env)
    AI_REPORT_PROVIDER=anthropic               # none = template only, no key needed
    AI_REPORT_MODEL=<model name>               # check your provider's current model list
    ANTHROPIC_API_KEY=...                      # key name depends on provider

## Try it without any API key
    cd backend
    python -m report_agent.demo                # low / medium / high synthetic sessions
    python -m report_agent.demo --llm          # same, using the configured provider
    python -m unittest discover -s tests -v

## API (invigilator/administrator only)
    POST /reports/sessions/{id}/generate?force=false&language=en&style=concise|detailed
    GET  /reports/sessions/{id}                # generates lazily if submitted and missing
    GET  /reports?examination_id=&risk_label=Low|Medium|High
A report is also generated automatically (background task) when a candidate submits.
Sessions auto-submitted by the rule engine get theirs lazily on first GET.

## Contract with Module 5 (integrity scoring teammate)
Create backend/integrity_scoring.py exposing
    calculate_integrity_score(metrics: report_agent.SessionMetrics) -> {"score": 0-100, "risk_label": "Low|Medium|High"}
It is auto-detected. Until then a PROVISIONAL formula is used and reports show
score_source="provisional_fallback".

## Files changed in existing code
main.py (include router), models.py (AIIntegrityReport table - created automatically),
routers/sessions.py (3 lines in submit: background task), requirements.txt, .env.example.
