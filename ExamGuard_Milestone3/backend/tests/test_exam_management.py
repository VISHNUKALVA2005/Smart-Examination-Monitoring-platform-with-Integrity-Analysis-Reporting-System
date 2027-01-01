import unittest

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from database import Base
from models import ExamSession, User
from routers.examinations import (
    ExamEditIn,
    ExamIn,
    create_exam,
    get_exam_for_management,
    update_exam,
)


class ExaminationManagementTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(bind=self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.invigilator = User(
            full_name="Test Invigilator",
            email="invigilator@example.test",
            hashed_password="test-hash",
            role="invigilator",
        )
        self.candidate = User(
            full_name="Test Candidate",
            email="candidate@example.test",
            hashed_password="test-hash",
            role="candidate",
        )
        self.db.add_all([self.invigilator, self.candidate])
        self.db.commit()
        self.db.refresh(self.invigilator)
        self.db.refresh(self.candidate)

    def tearDown(self):
        self.db.close()
        self.engine.dispose()

    def question(self, text="What is 2 + 2?"):
        return {
            "question_text": text,
            "option_a": "3",
            "option_b": "4",
            "option_c": "5",
            "option_d": "6",
            "correct_option": "B",
        }

    def test_invigilator_can_review_and_persist_exam_edits_before_sessions(self):
        created = create_exam(
            ExamIn(
                title="Original Examination",
                description="Before edit",
                duration_minutes=20,
                questions=[self.question()],
            ),
            user=self.invigilator,
            db=self.db,
        )
        managed = get_exam_for_management(
            created["id"], user=self.invigilator, db=self.db
        )
        self.assertEqual(managed["questions"][0]["correct_option"], "B")
        self.assertTrue(managed["can_edit"])

        updated = update_exam(
            created["id"],
            ExamEditIn(
                title="Updated Examination",
                description="Saved in SQLite",
                duration_minutes=30,
                questions=[{
                    "id": managed["questions"][0]["id"],
                    **self.question("What is 3 + 3?"),
                    "correct_option": "C",
                }],
            ),
            user=self.invigilator,
            db=self.db,
        )
        self.assertEqual(updated["title"], "Updated Examination")
        self.assertEqual(updated["questions"][0]["question_text"], "What is 3 + 3?")
        self.assertEqual(updated["questions"][0]["correct_option"], "C")

    def test_edit_is_locked_after_candidate_session_exists(self):
        created = create_exam(
            ExamIn(
                title="Locked Examination",
                duration_minutes=20,
                questions=[self.question()],
            ),
            user=self.invigilator,
            db=self.db,
        )
        self.db.add(ExamSession(
            user_id=self.candidate.id,
            examination_id=created["id"],
            status="in_progress",
        ))
        self.db.commit()

        with self.assertRaises(HTTPException) as raised:
            update_exam(
                created["id"],
                ExamEditIn(
                    title="Attempted Change",
                    duration_minutes=25,
                    questions=[self.question()],
                ),
                user=self.invigilator,
                db=self.db,
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_invigilator_cannot_manage_another_invigilators_exam(self):
        other = User(
            full_name="Other Invigilator",
            email="other@example.test",
            hashed_password="test-hash",
            role="invigilator",
        )
        self.db.add(other)
        self.db.commit()
        self.db.refresh(other)
        created = create_exam(
            ExamIn(
                title="Owned Examination",
                duration_minutes=20,
                questions=[self.question()],
            ),
            user=self.invigilator,
            db=self.db,
        )
        with self.assertRaises(HTTPException) as raised:
            get_exam_for_management(created["id"], user=other, db=self.db)
        self.assertEqual(raised.exception.status_code, 403)


if __name__ == "__main__":
    unittest.main()
