import unittest
from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from detection_engine import (
    ActivityEvent,
    DetectionConfig as EngineConfig,
    SessionContext,
    evaluate_session_events,
)
from models import DetectionConfig, ExamSession, Examination, SessionEvent, SuspiciousEvent, User
from routers.detection import (
    evaluate_and_persist_session,
    to_engine_config,
    update_thresholds,
)
from schemas import ThresholdConfigUpdate


class DetectionEngineTests(unittest.TestCase):
    def setUp(self):
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=engine)
        self.db = sessionmaker(bind=engine)()
        self.addCleanup(engine.dispose)
        self.addCleanup(self.db.close)
        self.start = datetime(2026, 1, 1, 12, 0, 0)

    def context(self, **overrides):
        values = {
            "session_id": 1,
            "user_id": 2,
            "examination_id": 3,
            "status": "submitted",
            "started_at": self.start,
            "submitted_at": self.start + timedelta(minutes=5),
        }
        values.update(overrides)
        return SessionContext(**values)

    def test_tab_switch_thresholds_and_custom_configuration(self):
        events = [
            ActivityEvent("TAB_SWITCH", self.start + timedelta(seconds=index))
            for index in range(3)
        ]

        result = evaluate_session_events(self.context(), events)
        tab_alert = next(item for item in result if item.rule_code == "REPEATED_TAB_SWITCH")
        self.assertEqual((tab_alert.severity, tab_alert.observed_value), ("medium", 3))

        custom = EngineConfig(tab_switch_medium=2, tab_switch_high=4)
        custom_result = evaluate_session_events(self.context(), events, custom)
        custom_tab_alert = next(
            item for item in custom_result if item.rule_code == "REPEATED_TAB_SWITCH"
        )
        self.assertEqual(custom_tab_alert.severity, "medium")
        self.assertEqual(custom_tab_alert.threshold_value, 2)

        high_events = events + [
            ActivityEvent("TAB_SWITCH", self.start + timedelta(seconds=index))
            for index in range(3, 5)
        ]
        high_result = evaluate_session_events(self.context(), high_events)
        high_alert = next(
            item for item in high_result if item.rule_code == "REPEATED_TAB_SWITCH"
        )
        self.assertEqual((high_alert.severity, high_alert.observed_value), ("high", 5))

    def test_face_absence_duration_triggers_at_configured_threshold(self):
        events = [
            ActivityEvent("FACE_ABSENT", self.start),
            ActivityEvent("FACE_DETECTED", self.start + timedelta(seconds=11)),
        ]

        result = evaluate_session_events(self.context(), events)
        face_alert = next(item for item in result if item.rule_code == "FACE_ABSENCE")
        self.assertEqual(face_alert.severity, "medium")
        self.assertEqual(face_alert.observed_value, 11)

    def test_inactivity_and_multiple_rules_are_reported(self):
        events = [
            ActivityEvent("TAB_SWITCH", self.start + timedelta(seconds=index))
            for index in range(5)
        ]
        for index in range(3):
            lost_at = self.start + timedelta(seconds=5 + index * 2)
            events.extend(
                [
                    ActivityEvent("FOCUS_LOST", lost_at),
                    ActivityEvent("FOCUS_GAINED", lost_at + timedelta(seconds=1)),
                ]
            )
        events.append(
            ActivityEvent("USER_INTERACTION", self.start + timedelta(seconds=75))
        )

        result = evaluate_session_events(self.context(), events)
        rule_codes = {item.rule_code for item in result}
        self.assertIn("REPEATED_TAB_SWITCH", rule_codes)
        self.assertIn("REPEATED_FOCUS_LOSS", rule_codes)
        self.assertIn("PROLONGED_INACTIVITY", rule_codes)
        self.assertIn("REPEATED_SUSPICIOUS_ACTIVITY", rule_codes)

    def test_activity_below_threshold_does_not_trigger_tab_alert(self):
        events = [
            ActivityEvent("TAB_SWITCH", self.start + timedelta(seconds=index))
            for index in range(2)
        ]

        result = evaluate_session_events(self.context(), events)
        self.assertFalse(any(item.rule_code == "REPEATED_TAB_SWITCH" for item in result))

    def test_invalid_or_missing_activity_timestamps_are_ignored(self):
        malformed = ActivityEvent("TAB_SWITCH", None)
        result = evaluate_session_events(self.context(), [None, malformed])
        self.assertEqual(result, [])

    def test_threshold_update_is_applied_to_engine_configuration(self):
        administrator = User(
            full_name="Admin",
            email="admin@example.test",
            hashed_password="not-a-real-password-hash",
            role="administrator",
        )
        self.db.add(administrator)
        self.db.commit()

        payload = ThresholdConfigUpdate(
            tab_switch_medium=2,
            tab_switch_high=4,
            face_absence_medium_sec=8,
            face_absence_high_sec=20,
        )
        update_thresholds(payload, user=administrator, db=self.db)
        config_record = self.db.query(DetectionConfig).one()
        engine_config = to_engine_config(config_record)

        events = [
            ActivityEvent("TAB_SWITCH", self.start + timedelta(seconds=index))
            for index in range(2)
        ]
        result = evaluate_session_events(self.context(), events, engine_config)
        tab_alert = next(item for item in result if item.rule_code == "REPEATED_TAB_SWITCH")
        self.assertEqual(tab_alert.threshold_value, 2)

    def test_persistence_updates_existing_alert_instead_of_duplicating_it(self):
        candidate = User(
            full_name="Candidate",
            email="candidate@example.test",
            hashed_password="not-a-real-password-hash",
            role="candidate",
        )
        self.db.add(candidate)
        self.db.flush()
        examination = Examination(title="Test exam", created_by=candidate.id)
        self.db.add(examination)
        self.db.flush()
        exam_session = ExamSession(
            user_id=candidate.id,
            examination_id=examination.id,
            status="submitted",
            started_at=self.start,
            submitted_at=self.start + timedelta(minutes=1),
        )
        self.db.add(exam_session)
        self.db.flush()
        for index in range(3):
            self.db.add(
                SessionEvent(
                    session_id=exam_session.id,
                    event_type="TAB_SWITCH",
                    occurred_at=self.start + timedelta(seconds=index),
                )
            )
        self.db.commit()

        _, first_alerts = evaluate_and_persist_session(self.db, exam_session)
        first_id = next(
            item.id for item in first_alerts if item.rule_code == "REPEATED_TAB_SWITCH"
        )
        _, second_alerts = evaluate_and_persist_session(self.db, exam_session)
        second_id = next(
            item.id for item in second_alerts if item.rule_code == "REPEATED_TAB_SWITCH"
        )

        self.assertEqual(first_id, second_id)
        self.assertEqual(self.db.query(SuspiciousEvent).count(), len(second_alerts))


if __name__ == "__main__":
    unittest.main()
