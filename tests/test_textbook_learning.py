import os
import secrets
import tempfile
import unittest
from unittest.mock import patch

from flask import Flask

from auth_utils import load_user
from blueprints import ai as ai_blueprint
from blueprints import auth as auth_blueprint
from blueprints import library as library_blueprint
from blueprints import student as student_blueprint
from extensions import csrf
from models import QuizAttempt, QuizResult, Resource, ResourceChunk, User, db
from services.ai_service import AIError


class TextbookLearningTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.upload_dir = os.path.join(self.temp_dir.name, "pdfs")
        os.makedirs(self.upload_dir)
        self.app = Flask(
            __name__,
            template_folder=os.path.join(os.path.dirname(__file__), "..", "templates"),
        )
        self.app.config.update(
            SECRET_KEY="learning-test",
            SQLALCHEMY_DATABASE_URI="sqlite://",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            UPLOAD_FOLDER=self.upload_dir,
            COVER_UPLOAD_FOLDER=os.path.join(self.temp_dir.name, "covers"),
            MAX_CONTENT_LENGTH=25 * 1024 * 1024,
            WTF_CSRF_ENABLED=False,
            AI_DEMO_MODE=False,
            TESTING=True,
        )
        db.init_app(self.app)
        csrf.init_app(self.app)
        self.app.before_request(load_user)
        for blueprint in (
            auth_blueprint.bp,
            ai_blueprint.bp,
            library_blueprint.bp,
            student_blueprint.bp,
        ):
            self.app.register_blueprint(blueprint)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.client = self.app.test_client()
        self.student = self._user("student", "5")
        self.science = self._resource(
            "Class Five Science", "5", "Science", "Plants",
            (
                "Green plants use sunlight and water to make food by photosynthesis. "
                "The leaves take in carbon dioxide and release oxygen during this process."
            )
        )
        self.math = self._resource(
            "Class Five Mathematics", "5", "Mathematics", "Fractions",
            "A fraction represents part of a whole. The numerator counts equal parts."
        )
        self.other_class = self._resource(
            "Class Six Science", "6", "Science", "Plants",
            "Class six photosynthesis content must remain private."
        )
        db.session.commit()
        self._login(self.student)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()
        self.temp_dir.cleanup()

    def _user(self, role, class_name=None):
        user = User(
            username="{}-{}".format(role, secrets.token_hex(4)),
            name=role.title(),
            role=role,
            class_name=class_name,
        )
        user.set_password("test-password")
        db.session.add(user)
        db.session.flush()
        return user

    def _resource(self, title, grade, subject, chapter, text):
        resource = Resource(
            title=title,
            category="Textbook",
            class_name=grade,
            subject=subject,
            chapter=chapter,
            file_path="{}.pdf".format(secrets.token_hex(4)),
            index_status="indexed",
        )
        db.session.add(resource)
        db.session.flush()
        db.session.add(ResourceChunk(
            resource_id=resource.id,
            class_name=grade,
            subject=subject,
            page=3,
            text=text,
        ))
        return resource

    def _login(self, user):
        with self.client.session_transaction() as session:
            session["user_id"] = user.id

    def test_student_textbook_choices_are_limited_to_own_class(self):
        response = self.client.get("/student/flashcards/ai")
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Class Five Science", response.data)
        self.assertIn(b"Class Five Mathematics", response.data)
        self.assertNotIn(b"Class Six Science", response.data)
        response.close()

        self.assertEqual(
            self.client.get(
                "/student/flashcards/ai?resource_id={}".format(self.other_class.id)
            ).status_code,
            404,
        )
        self.assertEqual(
            self.client.get("/student/quiz?resource_id=99999").status_code,
            200,
        )

    def test_flashcards_use_only_selected_textbook_and_include_provenance(self):
        generated = [
            {"question": "What do plants use?", "answer": "Sunlight and water.", "source_page": 3}
            for _ in range(8)
        ]
        with patch.object(ai_blueprint, "_rate_limited", return_value=False), \
             patch.object(ai_blueprint, "generate_flashcards", return_value=generated) as generate:
            response = self.client.post(
                "/student/flashcards/ai",
                data={
                    "resource_id": str(self.science.id),
                    "chapter": "Plants",
                    "language": "en",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Class Five Science", response.data)
        self.assertIn(b'"source_page": 3', response.data)
        self.assertIn(b'"source_title": "Class Five Science"', response.data)
        self.assertIn("photosynthesis", generate.call_args.args[4].lower())
        self.assertNotIn("fraction represents", generate.call_args.args[4].lower())
        response.close()

    def test_invalid_or_empty_textbook_does_not_call_gemini_generator(self):
        with patch.object(ai_blueprint, "_rate_limited", return_value=False), \
             patch.object(ai_blueprint, "generate_flashcards") as generate:
            response = self.client.post(
                "/student/flashcards/ai",
                data={
                    "resource_id": str(self.other_class.id),
                    "chapter": "Plants",
                    "language": "en",
                },
            )
            self.assertEqual(response.status_code, 404)

            ResourceChunk.query.filter_by(resource_id=self.science.id).delete()
            db.session.commit()
            response = self.client.post(
                "/student/flashcards/ai",
                data={
                    "resource_id": str(self.science.id),
                    "chapter": "Plants",
                    "language": "en",
                },
            )
        self.assertEqual(response.status_code, 200)
        generate.assert_not_called()
        self.assertIn(b"insufficient indexed text", response.data.lower())
        response.close()

    def test_gemini_unavailable_does_not_return_sample_flashcards(self):
        with patch.object(ai_blueprint, "_rate_limited", return_value=False), \
             patch.object(
                 ai_blueprint,
                 "generate_flashcards",
                 side_effect=AIError("Gemini is temporarily unavailable.")
             ):
            response = self.client.post(
                "/student/flashcards/ai",
                data={
                    "resource_id": str(self.science.id),
                    "chapter": "Plants",
                    "language": "en",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"Flashcards could not be generated", response.data)
        self.assertNotIn(b'"answer":', response.data)
        response.close()

    def test_quiz_hides_answers_until_submission_and_scores_with_explanations(self):
        generated = [
            {
                "question": "What do plants use to make food?",
                "options": ["Sunlight", "Plastic", "Metal", "Sand"],
                "answer_index": 0,
                "explanation": "The page explains that plants use sunlight.",
                "source_page": 3,
            },
            {
                "question": "Which process makes plant food?",
                "options": ["Photosynthesis", "Melting", "Freezing", "Rusting"],
                "answer_index": 0,
                "explanation": "Photosynthesis is the process described in the text.",
                "source_page": 3,
            },
        ]
        with patch("blueprints.student._rate_limited", return_value=False), \
             patch("blueprints.student.generate_quiz", return_value=generated) as generate:
            response = self.client.post(
                "/student/quiz",
                data={
                    "resource_id": str(self.science.id),
                    "chapter": "Plants",
                    "n_questions": "2",
                    "language": "en",
                },
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"What do plants use", response.data)
        self.assertIn(b"Page 3", response.data)
        self.assertNotIn(b"Correct answer", response.data)
        self.assertNotIn(b"The page explains", response.data)
        self.assertIn("photosynthesis", generate.call_args.args[4].lower())
        response.close()
        with self.client.session_transaction() as session:
            self.assertIn("active_quiz_id", session)
            self.assertNotIn("active_quiz", session)
            self.assertNotIn("answer_index", repr(dict(session)))
            attempt_id = session["active_quiz_id"]
        attempt = db.session.get(QuizAttempt, attempt_id)
        self.assertIn('"answer_index": 0', attempt.questions_json)

        response = self.client.post(
            "/student/quiz/submit",
            data={"q1": "0", "q2": "0"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(b"2 / 2", response.data)
        self.assertIn(b"The page explains", response.data)
        self.assertIn(b"Correct answer", response.data)
        self.assertEqual(QuizResult.query.filter_by(student_id=self.student.id).one().score, 2)
        response.close()

    def test_quiz_invalid_textbook_and_question_count_are_rejected(self):
        with patch("blueprints.student._rate_limited", return_value=False), \
             patch("blueprints.student.generate_quiz") as generate:
            response = self.client.post(
                "/student/quiz",
                data={
                    "resource_id": str(self.other_class.id),
                    "chapter": "Plants",
                    "n_questions": "3",
                },
            )
            self.assertEqual(response.status_code, 404)
            response = self.client.post(
                "/student/quiz",
                data={
                    "resource_id": str(self.science.id),
                    "chapter": "Plants",
                    "n_questions": "99",
                },
            )
        self.assertEqual(response.status_code, 302)
        generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
