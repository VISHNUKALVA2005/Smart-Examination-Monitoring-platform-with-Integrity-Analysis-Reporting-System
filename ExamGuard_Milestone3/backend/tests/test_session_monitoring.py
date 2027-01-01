import unittest
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import (
    CandidateAnswer,
    ExamSession,
    Examination,
    ExaminationQuestion,
    SessionEvent,
    User,
)
from routers.detection import safe_evaluate_session
from routers.sessions import (
    auto_submit_if_critical,
    examination_session_history,
    monitoring_sessions,
)


class SessionMonitoringTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)

        self.invigilator = User(
            full_name="Demo Invigilator",
            email="invigilator@example.test",
            hashed_password="test-hash",
            role="invigilator",
        )
        self.candidate = User(
            full_name="Demo Candidate",
            email="candidate@example.test",
            hashed_password="test-hash",
            role="candidate",
        )
        self.db.add_all([self.invigilator, self.candidate])
        self.db.commit()
        self.db.refresh(self.invigilator)
        self.db.refresh(self.candidate)

        self.exam = Examination(
            title="Milestone 2 Demo Exam",
            description="Test exam",
            duration_minutes=20,
            created_by=self.invigilator.id,
            is_published=True,
        )
        self.db.add(self.exam)
        self.db.flush()
        self.question = ExaminationQuestion(
            examination_id=self.exam.id,
            question_text="What is 2 + 2?",
            option_a="4",
            option_b="3",
            option_c="5",
            option_d="6",
            correct_option="A",
        )
        self.db.add(self.question)
        self.session = ExamSession(
            user_id=self.candidate.id,
            examination_id=self.exam.id,
            status="in_progress",
            started_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=2),
        )
        self.db.add(self.session)
        self.db.commit()
        self.db.refresh(self.session)

    def test_live_monitoring_returns_event_counts(self):
        for event_type in ["TAB_SWITCH", "TAB_SWITCH", "FOCUS_LOST", "FACE_ABSENT"]:
            self.db.add(SessionEvent(
                session_id=self.session.id,
                event_type=event_type,
                description="test event",
            ))
        self.db.commit()

        records = monitoring_sessions(user=self.invigilator, db=self.db)
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["tab_switch_count"], 2)
        self.assertEqual(records[0]["focus_loss_count"], 1)
        self.assertEqual(records[0]["face_absent_count"], 1)

    def test_exam_history_returns_candidate_events_and_timestamps(self):
        self.db.add(SessionEvent(
            session_id=self.session.id,
            event_type="TAB_SWITCH",
            description="Candidate switched tabs",
        ))
        self.db.commit()

        history = examination_session_history(
            self.exam.id,
            user=self.invigilator,
            db=self.db,
        )
        self.assertEqual(history["exam_title"], self.exam.title)
        self.assertEqual(len(history["sessions"]), 1)
        self.assertEqual(history["sessions"][0]["candidate_name"], self.candidate.full_name)
        self.assertEqual(history["sessions"][0]["events"][0]["event_type"], "TAB_SWITCH")

    def test_critical_fullscreen_exit_rule_auto_submits_session(self):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for index in range(3):
            self.db.add(SessionEvent(
                session_id=self.session.id,
                event_type="FULLSCREEN_EXIT",
                description="Candidate exited fullscreen",
                occurred_at=now - timedelta(seconds=3 - index),
            ))
        self.db.commit()

        alerts = safe_evaluate_session(self.db, self.session)
        result = auto_submit_if_critical(self.db, self.session, alerts)

        self.assertTrue(result["auto_submitted"])
        self.assertEqual(self.session.status, "submitted")
        self.assertIn("fullscreen-exit threshold", result["submission_reason"])

    def test_critical_face_absence_rule_auto_submits_after_configured_limit(self):
        absent_since = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=125)
        self.db.add(SessionEvent(
            session_id=self.session.id,
            event_type="FACE_ABSENT",
            description="No face detected in webcam sample",
            occurred_at=absent_since,
        ))
        self.db.commit()

        alerts = safe_evaluate_session(self.db, self.session)
        result = auto_submit_if_critical(self.db, self.session, alerts)

        self.assertTrue(result["auto_submitted"])
        self.assertEqual(self.session.status, "submitted")
        self.assertIn("face absence threshold", result["submission_reason"])

    def test_critical_tab_switch_rule_auto_submits_session(self):
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        for index in range(4):
            self.db.add(SessionEvent(
                session_id=self.session.id,
                event_type="TAB_SWITCH",
                description="Candidate switched tabs",
                occurred_at=now - timedelta(seconds=4 - index),
            ))
        self.db.add(CandidateAnswer(
            session_id=self.session.id,
            question_id=self.question.id,
            selected_option="A",
        ))
        self.db.commit()

        alerts = safe_evaluate_session(self.db, self.session)
        result = auto_submit_if_critical(self.db, self.session, alerts)

        self.assertTrue(result["auto_submitted"])
        self.assertEqual(self.session.status, "submitted")
        self.assertEqual(result["score"], 1)
        self.assertIn("tab-switch threshold", result["submission_reason"])


if __name__ == "__main__":
    unittest.main()
