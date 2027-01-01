from sqlalchemy import inspect, text
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from database import Base, engine
from routers.authentication import router as auth_router
from routers.sessions import router as sessions_router
from routers.photos import router as photos_router
from routers.exams import router as exams_router
from routers.examinations import router as examinations_router
from routers.detection import router as detection_router
from routers.analytics import router as analytics_router
from routers.reports import router as reports_router
import models  # noqa: F401 - registers all SQLAlchemy models before create_all

Base.metadata.create_all(bind=engine)
# Add new detection columns to existing SQLite databases.
inspector = inspect(engine)
columns = {
    column["name"]
    for column in inspector.get_columns("detection_configs")
}

with engine.begin() as connection:
    if "fullscreen_exit_high" not in columns:
        connection.execute(text(
            "ALTER TABLE detection_configs "
            "ADD COLUMN fullscreen_exit_high INTEGER NOT NULL DEFAULT 3"
        ))

    if "fullscreen_exit_high_severity" not in columns:
        connection.execute(text(
            "ALTER TABLE detection_configs "
            "ADD COLUMN fullscreen_exit_high_severity "
            "VARCHAR(20) NOT NULL DEFAULT 'high'"
        ))


# Add submission reason to existing examination sessions.
session_columns = {
    column["name"]
    for column in inspect(engine).get_columns("exam_sessions")
}

if "submission_reason" not in session_columns:
    with engine.begin() as connection:
        connection.execute(text(
            "ALTER TABLE exam_sessions "
            "ADD COLUMN submission_reason VARCHAR(255)"
        ))



# Align legacy default thresholds with the documented demo rules while
# preserving values that an administrator has explicitly customized.
with engine.begin() as connection:
    config_columns = {column["name"] for column in inspect(engine).get_columns("detection_configs")}
    if {"tab_switch_high", "face_absence_high_sec"}.issubset(config_columns):
        connection.execute(text(
            "UPDATE detection_configs SET tab_switch_high = 4 "
            "WHERE tab_switch_medium = 3 AND tab_switch_high = 5"
        ))
        connection.execute(text(
            "UPDATE detection_configs SET face_absence_high_sec = 120 "
            "WHERE face_absence_medium_sec = 10 AND face_absence_high_sec = 30"
        ))

app = FastAPI(title="ExamGuard - Milestone 3 API", version="3.0.0", description="Examination management, browser activity logging, OpenCV face presence monitoring and rule-based integrity alerts")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["*"], allow_headers=["*"])
app.include_router(auth_router)
app.include_router(sessions_router)
app.include_router(photos_router)
app.include_router(exams_router)
app.include_router(examinations_router)
app.include_router(detection_router)
app.include_router(analytics_router)
app.include_router(reports_router)

@app.get("/")
def root(): return {"message": "ExamGuard Milestone 3 API is running", "docs": "/docs"}

@app.get("/health")
def health(): return {"status": "ok"}
