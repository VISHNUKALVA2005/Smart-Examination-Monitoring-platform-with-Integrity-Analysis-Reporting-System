"""Isolated unit and API tests for the ExamGuard Data Science Analytics Module.

Uses an in-memory SQLite database so the project's examguard.db is never
modified during test execution.
"""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from analytics.clustering import run_session_clustering
from analytics.cohort_profiling import compute_cohort_risk_profiles
from analytics.config import DEFAULT_ANALYTICS_CONFIG
from analytics.data_loader import build_session_feature_frame, load_analytics_dataset
from analytics.event_frequency import analyze_event_frequency
from analytics.integrity_analysis import (
    analyze_integrity_distribution,
    calculate_integrity_score,
)
from analytics.visualizations import (
    render_cohort_risk_chart,
    render_event_frequency_heatmap,
    render_integrity_distribution_chart,
    render_session_clusters_chart,
)
from auth_utils import create_access_token
from database import Base
from models import ExamSession, Examination, SessionEvent, SuspiciousEvent, User
from routers.analytics import (
    get_analytics_summary,
    get_cohort_risk,
    get_cohort_risk_chart,
    get_event_frequency,
    get_event_frequency_chart,
    get_integrity_distribution,
    get_integrity_distribution_chart,
    get_session_clusters,
    get_session_clusters_chart,
    router as analytics_router,
)
from routers.authentication import get_current_user, require_role

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class AnalyticsModuleTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.SessionLocal = sessionmaker(bind=self.engine)
        self.db = self.SessionLocal()

        self.admin = User(
            full_name="Analytics Admin",
            email="admin@analytics.test",
            hashed_password="hash",
            role="administrator",
        )
        self.invigilator_a = User(
            full_name="Invigilator A",
            email="invig_a@analytics.test",
            hashed_password="hash",
            role="invigilator",
        )
        self.invigilator_b = User(
            full_name="Invigilator B",
            email="invig_b@analytics.test",
            hashed_password="hash",
            role="invigilator",
        )
        self.cand_1 = User(
            full_name="Candidate 1",
            email="cand1@analytics.test",
            hashed_password="hash",
            role="candidate",
        )
        self.cand_2 = User(
            full_name="Candidate 2",
            email="cand2@analytics.test",
            hashed_password="hash",
            role="candidate",
        )
        self.db.add_all(
            [self.admin, self.invigilator_a, self.invigilator_b, self.cand_1, self.cand_2]
        )
        self.db.commit()
        for user in [self.admin, self.invigilator_a, self.invigilator_b, self.cand_1, self.cand_2]:
            self.db.refresh(user)

        self.exam_a = Examination(
            title="Cohort Alpha Exam",
            description="Owned by Invigilator A",
            duration_minutes=30,
            created_by=self.invigilator_a.id,
            is_published=True,
        )
        self.exam_b = Examination(
            title="Cohort Beta Exam",
            description="Owned by Invigilator B",
            duration_minutes=30,
            created_by=self.invigilator_b.id,
            is_published=True,
        )
        self.db.add_all([self.exam_a, self.exam_b])
        self.db.commit()
        self.db.refresh(self.exam_a)
        self.db.refresh(self.exam_b)

        self.base_time = datetime(2026, 6, 1, 9, 0, 0)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def _seed_diverse_sessions(self):
        """Seed 6 sessions across 2 examinations with varied behavioral patterns."""
        # Low-risk sessions in Exam A (0 alerts)
        s1 = ExamSession(
            user_id=self.cand_1.id,
            examination_id=self.exam_a.id,
            status="submitted",
            started_at=self.base_time,
            submitted_at=self.base_time + timedelta(minutes=25),
        )
        s2 = ExamSession(
            user_id=self.cand_2.id,
            examination_id=self.exam_a.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=1),
            submitted_at=self.base_time + timedelta(hours=1, minutes=20),
        )
        # Moderate-activity sessions in Exam A (1 medium alert each)
        s3 = ExamSession(
            user_id=self.cand_1.id,
            examination_id=self.exam_a.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=2),
            submitted_at=self.base_time + timedelta(hours=2, minutes=18),
        )
        # High-activity sessions in Exam B (multiple high & medium alerts)
        s4 = ExamSession(
            user_id=self.cand_1.id,
            examination_id=self.exam_b.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=3),
            submitted_at=self.base_time + timedelta(hours=3, minutes=10),
        )
        s5 = ExamSession(
            user_id=self.cand_2.id,
            examination_id=self.exam_b.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=4),
            submitted_at=self.base_time + timedelta(hours=4, minutes=12),
        )
        s6 = ExamSession(
            user_id=self.cand_2.id,
            examination_id=self.exam_b.id,
            status="in_progress",
            started_at=None,
            submitted_at=None,
        )
        self.db.add_all([s1, s2, s3, s4, s5, s6])
        self.db.commit()
        for s in [s1, s2, s3, s4, s5, s6]:
            self.db.refresh(s)

        events = [
            SessionEvent(session_id=s1.id, event_type="USER_INTERACTION", occurred_at=self.base_time + timedelta(minutes=2)),
            SessionEvent(session_id=s2.id, event_type="FACE_DETECTED", occurred_at=self.base_time + timedelta(hours=1, minutes=5)),
            SessionEvent(session_id=s3.id, event_type="TAB_SWITCH", occurred_at=self.base_time + timedelta(hours=2, minutes=3)),
            SessionEvent(session_id=s3.id, event_type="TAB_SWITCH", occurred_at=self.base_time + timedelta(hours=2, minutes=4)),
            SessionEvent(session_id=s3.id, event_type="FOCUS_LOST", occurred_at=self.base_time + timedelta(hours=2, minutes=5)),
            SessionEvent(session_id=s4.id, event_type="TAB_SWITCH", occurred_at=self.base_time + timedelta(hours=3, minutes=2)),
            SessionEvent(session_id=s4.id, event_type="TAB_SWITCH", occurred_at=self.base_time + timedelta(hours=3, minutes=3)),
            SessionEvent(session_id=s4.id, event_type="FULLSCREEN_EXIT", occurred_at=self.base_time + timedelta(hours=3, minutes=4)),
            SessionEvent(session_id=s4.id, event_type="FACE_ABSENT", occurred_at=self.base_time + timedelta(hours=3, minutes=5)),
            SessionEvent(session_id=s5.id, event_type="PAGE_LEAVE", occurred_at=self.base_time + timedelta(hours=4, minutes=2)),
            SessionEvent(session_id=s5.id, event_type="FOCUS_LOST", occurred_at=self.base_time + timedelta(hours=4, minutes=3)),
            SessionEvent(session_id=s6.id, event_type="TAB_SWITCH", occurred_at=None),
        ]
        self.db.add_all(events)

        alerts = [
            SuspiciousEvent(
                user_id=s3.user_id,
                examination_id=s3.examination_id,
                session_id=s3.id,
                rule_code="REPEATED_TAB_SWITCH",
                event_type="TAB_SWITCH",
                observed_value=3,
                threshold_value=3,
                metric_unit="count",
                severity="medium",
                explanation="Medium tab switches",
                dedup_key=f"s3-tab-{s3.id}",
            ),
            SuspiciousEvent(
                user_id=s4.user_id,
                examination_id=s4.examination_id,
                session_id=s4.id,
                rule_code="REPEATED_TAB_SWITCH",
                event_type="TAB_SWITCH",
                observed_value=5,
                threshold_value=4,
                metric_unit="count",
                severity="high",
                explanation="High tab switches",
                dedup_key=f"s4-tab-{s4.id}",
            ),
            SuspiciousEvent(
                user_id=s4.user_id,
                examination_id=s4.examination_id,
                session_id=s4.id,
                rule_code="REPEATED_FULLSCREEN_EXIT",
                event_type="FULLSCREEN_EXIT",
                observed_value=3,
                threshold_value=3,
                metric_unit="count",
                severity="high",
                explanation="High fullscreen exits",
                dedup_key=f"s4-fs-{s4.id}",
            ),
            SuspiciousEvent(
                user_id=s4.user_id,
                examination_id=s4.examination_id,
                session_id=s4.id,
                rule_code="FACE_ABSENCE",
                event_type="FACE_ABSENT",
                observed_value=15,
                threshold_value=10,
                metric_unit="seconds",
                severity="medium",
                explanation="Medium face absence",
                dedup_key=f"s4-face-{s4.id}",
            ),
            SuspiciousEvent(
                user_id=s5.user_id,
                examination_id=s5.examination_id,
                session_id=s5.id,
                rule_code="PAGE_LEAVE_DETECTED",
                event_type="PAGE_LEAVE",
                observed_value=1,
                threshold_value=1,
                metric_unit="count",
                severity="low",
                explanation="Low page leave",
                dedup_key=f"s5-pl-{s5.id}",
            ),
            SuspiciousEvent(
                user_id=s5.user_id,
                examination_id=s5.examination_id,
                session_id=s5.id,
                rule_code="PROLONGED_PAGE_LEAVE",
                event_type="PAGE_LEAVE",
                observed_value=35,
                threshold_value=30,
                metric_unit="seconds",
                severity="high",
                explanation="High page leave",
                dedup_key=f"s5-ppl-{s5.id}",
            ),
            SuspiciousEvent(
                user_id=s6.user_id,
                examination_id=s6.examination_id,
                session_id=s6.id,
                rule_code="REPEATED_TAB_SWITCH",
                event_type="TAB_SWITCH",
                observed_value=4,
                threshold_value=4,
                metric_unit="count",
                severity="high",
                explanation="High tab switches",
                dedup_key=f"s6-tab-{s6.id}",
            ),
        ]
        self.db.add_all(alerts)
        self.db.commit()
        return [s1, s2, s3, s4, s5, s6]

    def test_integrity_score_calculation_and_boundaries(self):
        self.assertEqual(calculate_integrity_score(0, 0, 0), 100.0)
        self.assertEqual(calculate_integrity_score(1, 1, 1), 65.0)
        self.assertEqual(calculate_integrity_score(0, 0, 10), 0.0)

    def test_empty_datasets_across_all_analytics_and_charts(self):
        dataset = load_analytics_dataset(self.db)
        integrity = analyze_integrity_distribution(dataset)
        event_freq = analyze_event_frequency(dataset)
        clustering = run_session_clustering(dataset)
        cohorts = compute_cohort_risk_profiles(dataset)

        self.assertEqual(integrity["total_sessions"], 0)
        self.assertIsNone(integrity["average_score"])
        self.assertEqual(event_freq["total_events"], 0)
        self.assertEqual(event_freq["heatmap_matrix"].shape, (len(DEFAULT_ANALYTICS_CONFIG.analyzed_event_types), 24))
        self.assertEqual(clustering["status"], "insufficient_data")
        self.assertEqual(cohorts["total_cohorts"], 0)

        for png in [
            render_integrity_distribution_chart(integrity),
            render_event_frequency_heatmap(event_freq),
            render_session_clusters_chart(clustering),
            render_cohort_risk_chart(cohorts),
        ]:
            self.assertTrue(png.startswith(PNG_SIGNATURE))

    def test_integrity_distribution_on_populated_sessions(self):
        self._seed_diverse_sessions()
        dataset = load_analytics_dataset(self.db)
        result = analyze_integrity_distribution(dataset)

        self.assertEqual(result["total_sessions"], 6)
        self.assertEqual(result["max_score"], 100.0)
        self.assertEqual(result["min_score"], 50.0)  # s4 has 2 high (40) + 1 med (10) = 50
        bucket_sum = sum(item["session_count"] for item in result["score_ranges"])
        self.assertEqual(bucket_sum, 6)
        self.assertTrue(render_integrity_distribution_chart(result).startswith(PNG_SIGNATURE))

    def test_event_frequency_aggregation_and_heatmap_matrix(self):
        self._seed_diverse_sessions()
        dataset = load_analytics_dataset(self.db)
        result = analyze_event_frequency(dataset)

        self.assertEqual(result["total_events"], 12)
        self.assertEqual(result["event_type_counts"]["TAB_SWITCH"], 5)
        self.assertEqual(result["event_type_counts"]["FOCUS_LOST"], 2)
        self.assertEqual(result["event_type_counts"]["FULLSCREEN_EXIT"], 1)

        matrix = result["heatmap_matrix"]
        self.assertEqual(matrix.shape, (len(DEFAULT_ANALYTICS_CONFIG.analyzed_event_types), 24))
        # s3 has 2 TAB_SWITCH at hour 11 (9 + 2h), s4 has 2 TAB_SWITCH at hour 12 (9 + 3h)
        # s6 TAB_SWITCH has occurred_at=None so it is excluded from hourly heatmap cells safely.
        self.assertEqual(int(matrix.loc["TAB_SWITCH", 11]), 2)
        self.assertEqual(int(matrix.loc["TAB_SWITCH", 12]), 2)
        # Frequency heatmap is session-based rather than hour-of-day based.
        self.assertEqual(result["frequency_bands"], ["0", "1-2", "3-5", "6+"])
        freq_matrix = result["frequency_heatmap_matrix"]
        self.assertEqual(list(freq_matrix.columns), ["0", "1-2", "3-5", "6+"])
        self.assertEqual(int(freq_matrix.loc["TAB_SWITCH"].sum()), len(dataset.sessions))
        self.assertTrue(render_event_frequency_heatmap(result).startswith(PNG_SIGNATURE))

    def test_kmeans_clustering_reproducibility_and_insufficient_or_flat_data(self):
        sessions = self._seed_diverse_sessions()
        dataset = load_analytics_dataset(self.db)
        clustering_a = run_session_clustering(dataset, n_clusters=3)
        clustering_b = run_session_clustering(dataset, n_clusters=3)

        self.assertEqual(clustering_a["status"], "ok")
        self.assertEqual(clustering_a["n_clusters"], 3)
        self.assertEqual(len(clustering_a["assignments"]), len(sessions))
        self.assertEqual([item["component"] for item in clustering_a["pca_components"]], ["PC1", "PC2"])
        self.assertTrue(clustering_a["pca_components"][0]["top_features"])
        self.assertEqual(
            [a["cluster_id"] for a in clustering_a["assignments"]],
            [a["cluster_id"] for a in clustering_b["assignments"]],
        )
        self.assertTrue(render_session_clusters_chart(clustering_a).startswith(PNG_SIGNATURE))

        # Identical feature vectors -> no_variation
        flat_features = build_session_feature_frame(dataset).head(3).copy()
        for col in DEFAULT_ANALYTICS_CONFIG.clustering_features:
            flat_features[col] = 0
        flat_features["integrity_score"] = 100.0
        flat_res = run_session_clustering(dataset, session_features=flat_features)
        self.assertEqual(flat_res["status"], "no_variation")

        # Fewer than 3 sessions -> insufficient_data
        small_res = run_session_clustering(dataset, session_features=flat_features.head(2))
        self.assertEqual(small_res["status"], "insufficient_data")

    def test_cohort_risk_profiling_and_missing_examination_id(self):
        self._seed_diverse_sessions()
        # Add a high-risk cohort and a session with missing examination_id and timestamps.
        exam_c = Examination(
            title="Cohort Gamma Exam",
            description="High risk cohort",
            duration_minutes=30,
            created_by=self.invigilator_a.id,
            is_published=True,
        )
        self.db.add(exam_c)
        self.db.flush()

        s_gamma = ExamSession(
            user_id=self.cand_1.id,
            examination_id=exam_c.id,
            status="submitted",
            started_at=self.base_time,
            submitted_at=self.base_time + timedelta(minutes=10),
        )
        unlinked = ExamSession(
            user_id=self.cand_1.id,
            examination_id=None,
            status="in_progress",
            started_at=None,
            submitted_at=None,
        )
        self.db.add_all([s_gamma, unlinked])
        self.db.flush()

        for idx in range(3):
            self.db.add(
                SuspiciousEvent(
                    user_id=self.cand_1.id,
                    examination_id=exam_c.id,
                    session_id=s_gamma.id,
                    rule_code=f"HIGH_RULE_{idx}",
                    event_type="TAB_SWITCH",
                    observed_value=5,
                    threshold_value=4,
                    metric_unit="count",
                    severity="high",
                    explanation="High risk test alert",
                    dedup_key=f"gamma-{s_gamma.id}-{idx}",
                )
            )
        self.db.commit()

        dataset = load_analytics_dataset(self.db)
        cohorts = compute_cohort_risk_profiles(dataset)

        self.assertEqual(cohorts["total_cohorts"], 4)
        by_name = {c["cohort_name"]: c for c in cohorts["cohorts"]}
        self.assertIn("Cohort Alpha Exam", by_name)
        self.assertIn("Cohort Beta Exam", by_name)
        self.assertIn("Cohort Gamma Exam", by_name)
        self.assertIn("Unlinked Examination", by_name)

        self.assertEqual(by_name["Cohort Alpha Exam"]["risk_level"], "Low risk")
        self.assertEqual(by_name["Cohort Beta Exam"]["risk_level"], "Medium risk")
        self.assertEqual(by_name["Cohort Gamma Exam"]["risk_level"], "High risk")
        self.assertTrue(render_cohort_risk_chart(cohorts).startswith(PNG_SIGNATURE))

    def test_analytics_api_auth_ownership_and_chart_endpoints(self):
        self._seed_diverse_sessions()

        # Verify expected analytics routes are registered on the router.
        registered_paths = {route.path for route in analytics_router.routes}
        self.assertTrue(
            {
                "/analytics/summary",
                "/analytics/integrity-distribution",
                "/analytics/event-frequency",
                "/analytics/session-clusters",
                "/analytics/cohort-risk",
                "/analytics/charts/integrity-distribution",
                "/analytics/charts/event-frequency",
                "/analytics/charts/session-clusters",
                "/analytics/charts/cohort-risk",
            }.issubset(registered_paths)
        )

        role_guard = require_role("invigilator", "administrator")

        # Missing or invalid JWT is rejected with 401.
        with self.assertRaises(HTTPException) as unauth_exc:
            get_current_user(credentials=None, db=self.db)
        self.assertEqual(unauth_exc.exception.status_code, 401)

        with self.assertRaises(HTTPException) as bad_tok_exc:
            get_current_user(
                credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials="invalid.jwt"),
                db=self.db,
            )
        self.assertEqual(bad_tok_exc.exception.status_code, 401)

        # Candidate JWT is authenticated but forbidden (403) from analytics.
        cand_token = create_access_token(self.cand_1.id, self.cand_1.role)
        cand_user = get_current_user(
            credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=cand_token),
            db=self.db,
        )
        with self.assertRaises(HTTPException) as cand_exc:
            role_guard(current_user=cand_user)
        self.assertEqual(cand_exc.exception.status_code, 403)

        # Invigilator A sees only Exam A across all summaries and charts, and gets 403 for Exam B.
        invig_a_token = create_access_token(self.invigilator_a.id, self.invigilator_a.role)
        invig_a_user = role_guard(
            current_user=get_current_user(
                credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=invig_a_token),
                db=self.db,
            )
        )
        invig_summary = get_analytics_summary(examination_id=None, user=invig_a_user, db=self.db)
        self.assertEqual(invig_summary["scope"], "scoped")
        self.assertEqual(invig_summary["total_examinations"], 1)
        self.assertEqual(invig_summary["total_sessions"], 3)
        self.assertEqual(invig_summary["total_suspicious_events"], 1)

        invig_integrity = get_integrity_distribution(examination_id=None, user=invig_a_user, db=self.db)
        self.assertEqual(invig_integrity["total_sessions"], 3)

        invig_events = get_event_frequency(examination_id=None, user=invig_a_user, db=self.db)
        self.assertEqual(invig_events["total_events"], 5)

        invig_clusters = get_session_clusters(n_clusters=3, examination_id=None, user=invig_a_user, db=self.db)
        self.assertEqual(invig_clusters["total_sessions"], 3)

        invig_cohorts = get_cohort_risk(examination_id=None, user=invig_a_user, db=self.db)
        self.assertEqual(invig_cohorts["total_cohorts"], 1)
        self.assertEqual(invig_cohorts["cohorts"][0]["cohort_name"], "Cohort Alpha Exam")

        for invig_chart_resp in [
            get_integrity_distribution_chart(examination_id=None, user=invig_a_user, db=self.db),
            get_event_frequency_chart(examination_id=None, user=invig_a_user, db=self.db),
            get_session_clusters_chart(n_clusters=3, examination_id=None, user=invig_a_user, db=self.db),
            get_cohort_risk_chart(examination_id=None, user=invig_a_user, db=self.db),
        ]:
            self.assertEqual(invig_chart_resp.media_type, "image/png")
            self.assertTrue(invig_chart_resp.body.startswith(PNG_SIGNATURE))

        for forbidden_call in [
            lambda: get_analytics_summary(examination_id=self.exam_b.id, user=invig_a_user, db=self.db),
            lambda: get_integrity_distribution_chart(examination_id=self.exam_b.id, user=invig_a_user, db=self.db),
            lambda: get_event_frequency_chart(examination_id=self.exam_b.id, user=invig_a_user, db=self.db),
            lambda: get_session_clusters_chart(n_clusters=3, examination_id=self.exam_b.id, user=invig_a_user, db=self.db),
            lambda: get_cohort_risk_chart(examination_id=self.exam_b.id, user=invig_a_user, db=self.db),
        ]:
            with self.assertRaises(HTTPException) as cross_exam_exc:
                forbidden_call()
            self.assertEqual(cross_exam_exc.exception.status_code, 403)

        with self.assertRaises(HTTPException) as missing_exam_exc:
            get_analytics_summary(examination_id=999999, user=invig_a_user, db=self.db)
        self.assertEqual(missing_exam_exc.exception.status_code, 404)

        # Administrator accesses platform-wide JSON and PNG chart endpoints.
        admin_token = create_access_token(self.admin.id, self.admin.role)
        admin_user = role_guard(
            current_user=get_current_user(
                credentials=HTTPAuthorizationCredentials(scheme="Bearer", credentials=admin_token),
                db=self.db,
            )
        )

        summary_json = get_analytics_summary(examination_id=None, user=admin_user, db=self.db)
        self.assertEqual(summary_json["scope"], "platform")
        self.assertEqual(summary_json["total_sessions"], 6)
        self.assertEqual(summary_json["total_suspicious_events"], 7)

        integrity_json = get_integrity_distribution(examination_id=None, user=admin_user, db=self.db)
        self.assertEqual(integrity_json["total_sessions"], 6)

        event_json = get_event_frequency(examination_id=None, user=admin_user, db=self.db)
        self.assertNotIn("heatmap_matrix", event_json)
        self.assertEqual(event_json["total_events"], 12)

        clusters_json = get_session_clusters(n_clusters=3, examination_id=None, user=admin_user, db=self.db)
        self.assertEqual(clusters_json["status"], "ok")

        cohorts_json = get_cohort_risk(examination_id=None, user=admin_user, db=self.db)
        self.assertEqual(cohorts_json["total_cohorts"], 2)

        for chart_resp in [
            get_integrity_distribution_chart(examination_id=None, user=admin_user, db=self.db),
            get_event_frequency_chart(examination_id=None, user=admin_user, db=self.db),
            get_session_clusters_chart(n_clusters=3, examination_id=None, user=admin_user, db=self.db),
            get_cohort_risk_chart(examination_id=None, user=admin_user, db=self.db),
        ]:
            self.assertEqual(chart_resp.media_type, "image/png")
            self.assertTrue(chart_resp.body.startswith(PNG_SIGNATURE))

    def test_invigilator_with_no_exams_and_both_dashboards_markup(self):
        from pathlib import Path

        self._seed_diverse_sessions()
        invig_no_exams = User(
            full_name="Invigilator C",
            email="invig_c@analytics.test",
            hashed_password="hash",
            role="invigilator",
        )
        self.db.add(invig_no_exams)
        self.db.commit()
        self.db.refresh(invig_no_exams)

        summary = get_analytics_summary(examination_id=None, user=invig_no_exams, db=self.db)
        self.assertEqual(summary["scope"], "scoped")
        self.assertEqual(summary["total_examinations"], 0)
        self.assertEqual(summary["total_sessions"], 0)
        self.assertEqual(summary["total_suspicious_events"], 0)

        for chart_resp in [
            get_integrity_distribution_chart(examination_id=None, user=invig_no_exams, db=self.db),
            get_event_frequency_chart(examination_id=None, user=invig_no_exams, db=self.db),
            get_session_clusters_chart(n_clusters=3, examination_id=None, user=invig_no_exams, db=self.db),
            get_cohort_risk_chart(examination_id=None, user=invig_no_exams, db=self.db),
        ]:
            self.assertEqual(chart_resp.media_type, "image/png")
            self.assertTrue(chart_resp.body.startswith(PNG_SIGNATURE))

        frontend_dir = Path(__file__).resolve().parents[2] / "frontend"
        required_ids = [
            "analyticsDashboardSection",
            "refreshAnalyticsBtn",
            "analyticsStatus",
            "kpiAvgIntegrity",
            "kpiTotalSessions",
            "kpiTotalSuspicious",
            "kpiTotalEvents",
            "analyticsFormulaNote",
            "chartIntegrityLoading",
            "chartIntegrityImg",
            "chartHeatmapLoading",
            "chartHeatmapImg",
            "chartClusterLoading",
            "chartClusterImg",
            "chartCohortLoading",
            "chartCohortImg",
            "clusterSummaryBody",
            "cohortSummaryBody",
            "js/admin-analytics.js",
        ]
        for page_name in ["admin-dashboard.html", "invigilator-dashboard.html"]:
            html = (frontend_dir / page_name).read_text(encoding="utf-8")
            for token in required_ids:
                self.assertIn(token, html, msg=f"Missing {token} in {page_name}")

        invig_html = (frontend_dir / "invigilator-dashboard.html").read_text(encoding="utf-8")
        for existing_id in [
            "monitoringContainer",
            "alertsContainer",
            "exams",
            "refreshMonitoring",
            "refreshAlerts",
            "analyticsScopeNote",
            "kpiTotalExams",
        ]:
            self.assertIn(existing_id, invig_html)

        analytics_js = (frontend_dir / "js" / "admin-analytics.js").read_text(encoding="utf-8")
        self.assertIn(
            "Platform-Wide Analytics – All Historical and Newly Created Examinations",
            analytics_js,
        )

    def test_james_bond_platform_wide_analytics_scope_and_dynamic_refresh(self):
        """Verify James Bond (user_id=5) sees historical + future data without exam-management elevation."""
        from routers.examinations import get_exam_for_management

        iso_engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=iso_engine)
        iso_db = sessionmaker(bind=iso_engine)()
        self.addCleanup(iso_engine.dispose)
        self.addCleanup(iso_db.close)

        nikita = User(
            id=1,
            full_name="Nikita",
            email="nikita22@gmail.com",
            hashed_password="hash",
            role="invigilator",
        )
        cand = User(
            id=2,
            full_name="Candidate",
            email="cand@example.com",
            hashed_password="hash",
            role="candidate",
        )
        james_bond = User(
            id=5,
            full_name="James Bond",
            email="jamesbond007@gmail.com",
            hashed_password="hash",
            role="invigilator",
        )
        admin = User(
            id=6,
            full_name="Admin",
            email="administrator099@gmail.com",
            hashed_password="hash",
            role="administrator",
        )
        ordinary_invig = User(
            id=7,
            full_name="Ordinary Invigilator",
            email="ordinary@example.com",
            hashed_password="hash",
            role="invigilator",
        )
        iso_db.add_all([nikita, cand, james_bond, admin, ordinary_invig])
        iso_db.commit()

        # TEST 1: Historical examinations created by Nikita (user_id=1)
        ex1 = Examination(title="Historical Exam 1", duration_minutes=20, created_by=nikita.id, is_published=True)
        ex2 = Examination(title="Historical Exam 2", duration_minutes=25, created_by=nikita.id, is_published=True)
        iso_db.add_all([ex1, ex2])
        iso_db.flush()

        s1 = ExamSession(
            user_id=cand.id,
            examination_id=ex1.id,
            status="submitted",
            started_at=self.base_time,
            submitted_at=self.base_time + timedelta(minutes=15),
        )
        s2 = ExamSession(
            user_id=cand.id,
            examination_id=ex2.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=1),
            submitted_at=self.base_time + timedelta(hours=1, minutes=12),
        )
        iso_db.add_all([s1, s2])
        iso_db.flush()

        iso_db.add_all([
            SessionEvent(session_id=s1.id, event_type="TAB_SWITCH", occurred_at=self.base_time + timedelta(minutes=2)),
            SessionEvent(session_id=s2.id, event_type="FOCUS_LOST", occurred_at=self.base_time + timedelta(hours=1, minutes=3)),
            SuspiciousEvent(
                user_id=cand.id,
                examination_id=ex1.id,
                session_id=s1.id,
                rule_code="REPEATED_TAB_SWITCH",
                event_type="TAB_SWITCH",
                observed_value=4,
                threshold_value=4,
                metric_unit="count",
                severity="high",
                explanation="Historical alert",
                dedup_key=f"jb-hist-1-{s1.id}",
            ),
        ])
        iso_db.commit()

        jb_sum_1 = get_analytics_summary(examination_id=None, user=james_bond, db=iso_db)
        self.assertEqual(jb_sum_1["scope"], "platform")
        self.assertEqual(jb_sum_1["total_examinations"], 2)
        self.assertEqual(jb_sum_1["total_sessions"], 2)
        self.assertEqual(jb_sum_1["total_session_events"], 2)
        self.assertEqual(jb_sum_1["total_suspicious_events"], 1)

        # Management permissions remain strictly restricted for James Bond on Nikita's exam.
        with self.assertRaises(HTTPException) as mgmt_exc:
            get_exam_for_management(ex1.id, user=james_bond, db=iso_db)
        self.assertEqual(mgmt_exc.exception.status_code, 403)

        # TEST 2: James Bond creates a new examination + session + events
        ex_jb = Examination(title="James Bond Exam", duration_minutes=30, created_by=james_bond.id, is_published=True)
        iso_db.add(ex_jb)
        iso_db.flush()
        s_jb = ExamSession(
            user_id=cand.id,
            examination_id=ex_jb.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=2),
            submitted_at=self.base_time + timedelta(hours=2, minutes=10),
        )
        iso_db.add(s_jb)
        iso_db.flush()
        iso_db.add_all([
            SessionEvent(session_id=s_jb.id, event_type="PAGE_LEAVE", occurred_at=self.base_time + timedelta(hours=2, minutes=4)),
            SuspiciousEvent(
                user_id=cand.id,
                examination_id=ex_jb.id,
                session_id=s_jb.id,
                rule_code="PAGE_LEAVE_DETECTED",
                event_type="PAGE_LEAVE",
                observed_value=1,
                threshold_value=1,
                metric_unit="count",
                severity="low",
                explanation="JB exam alert",
                dedup_key=f"jb-new-{s_jb.id}",
            ),
        ])
        iso_db.commit()

        jb_sum_2 = get_analytics_summary(examination_id=None, user=james_bond, db=iso_db)
        self.assertEqual(jb_sum_2["total_examinations"], 3)
        self.assertEqual(jb_sum_2["total_sessions"], 3)
        self.assertEqual(jb_sum_2["total_session_events"], 3)
        self.assertEqual(jb_sum_2["total_suspicious_events"], 2)
        self.assertEqual(jb_sum_2["clustering"]["status"], "ok")

        # TEST 3: Nikita creates another examination + session + events; James Bond sees it on refresh
        ex_nikita_new = Examination(title="Nikita Future Exam", duration_minutes=20, created_by=nikita.id, is_published=True)
        iso_db.add(ex_nikita_new)
        iso_db.flush()
        s_nikita_new = ExamSession(
            user_id=cand.id,
            examination_id=ex_nikita_new.id,
            status="submitted",
            started_at=self.base_time + timedelta(hours=3),
            submitted_at=self.base_time + timedelta(hours=3, minutes=20),
        )
        iso_db.add(s_nikita_new)
        iso_db.flush()
        iso_db.add(
            SessionEvent(session_id=s_nikita_new.id, event_type="FULLSCREEN_EXIT", occurred_at=self.base_time + timedelta(hours=3, minutes=5))
        )
        iso_db.commit()

        # TEST 6: Repeated refreshes retrieve updated counts without duplicating events/alerts
        jb_sum_3a = get_analytics_summary(examination_id=None, user=james_bond, db=iso_db)
        jb_sum_3b = get_analytics_summary(examination_id=None, user=james_bond, db=iso_db)
        self.assertEqual(jb_sum_3a["total_examinations"], 4)
        self.assertEqual(jb_sum_3a["total_sessions"], 4)
        self.assertEqual(jb_sum_3a["total_session_events"], 4)
        self.assertEqual(jb_sum_3a["total_suspicious_events"], 2)
        self.assertEqual(jb_sum_3a, jb_sum_3b)

        # Ownership of historical exams did not change
        iso_db.refresh(ex1)
        iso_db.refresh(ex2)
        self.assertEqual(ex1.created_by, nikita.id)
        self.assertEqual(ex2.created_by, nikita.id)

        # TEST 4: Ordinary invigilator sees only their own examinations (0 here, and 403 on others)
        ord_sum = get_analytics_summary(examination_id=None, user=ordinary_invig, db=iso_db)
        self.assertEqual(ord_sum["scope"], "scoped")
        self.assertEqual(ord_sum["total_examinations"], 0)
        self.assertEqual(ord_sum["total_sessions"], 0)
        with self.assertRaises(HTTPException) as ord_exc:
            get_analytics_summary(examination_id=ex1.id, user=ordinary_invig, db=iso_db)
        self.assertEqual(ord_exc.exception.status_code, 403)

        # TEST 5 & TEST 7: Administrator and James Bond both succeed on all 4 JSON + 4 PNG endpoints
        admin_sum = get_analytics_summary(examination_id=None, user=admin, db=iso_db)
        self.assertEqual(admin_sum["scope"], "platform")
        self.assertEqual(admin_sum["total_examinations"], 4)
        self.assertEqual(admin_sum["total_sessions"], 4)

        for actor in [james_bond, admin]:
            self.assertEqual(get_integrity_distribution(examination_id=None, user=actor, db=iso_db)["total_sessions"], 4)
            self.assertEqual(get_event_frequency(examination_id=None, user=actor, db=iso_db)["total_events"], 4)
            self.assertEqual(get_session_clusters(n_clusters=3, examination_id=None, user=actor, db=iso_db)["total_sessions"], 4)
            self.assertEqual(get_cohort_risk(examination_id=None, user=actor, db=iso_db)["total_cohorts"], 4)
            for chart_fn in [
                get_integrity_distribution_chart,
                get_event_frequency_chart,
                lambda **kw: get_session_clusters_chart(n_clusters=3, **kw),
                get_cohort_risk_chart,
            ]:
                resp = chart_fn(examination_id=None, user=actor, db=iso_db)
                self.assertEqual(resp.media_type, "image/png")
                self.assertTrue(resp.body.startswith(PNG_SIGNATURE))


if __name__ == "__main__":
    unittest.main()
