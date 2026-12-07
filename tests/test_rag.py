import unittest
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from unittest.mock import patch, Mock

from models import db, Resource, ResourceChunk
from services import rag


class RagTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        self.app.config["UPLOAD_FOLDER"] = "unused"
        db.init_app(self.app)
        self.app_context = self.app.app_context()
        self.app_context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_context.pop()

    def test_chunk_text_uses_800_character_chunks_and_100_overlap(self):
        text = "A" * 1800
        chunks = rag.chunk_text(text, 1)
        self.assertGreater(len(chunks), 2)
        self.assertEqual(len(chunks[0]), 800)
        self.assertEqual(len(chunks[1]), 800)
        self.assertEqual(chunks[0][-100:], chunks[1][:100])

    def test_garbled_and_empty_page_detection(self):
        self.assertTrue(rag._garbled(""))
        self.assertTrue(rag._garbled("%%%%!!!!"))
        self.assertTrue(rag._garbled("one word"))
        self.assertFalse(rag._garbled("Normal school science text 123"))

    def test_subject_class_and_top_k_filtering(self):
        db.session.add_all([
            ResourceChunk(resource_id=1, class_name="5", subject="Science", page=1, text="Plants make food by photosynthesis"),
            ResourceChunk(resource_id=2, class_name="5", subject="Mathematics", page=2, text="Photosynthesis formulas"),
            ResourceChunk(resource_id=3, class_name="6", subject="Science", page=3, text="Photosynthesis in class six"),
        ])
        db.session.commit()
        self.assertIn("Plants", rag.retrieve("5", "Science", "photosynthesis", k=3))
        self.assertNotIn("class six", rag.retrieve("5", "Science", "photosynthesis", k=3).lower())
        self.assertEqual(rag.retrieve("5", "Science", "", k=3), "")
        self.assertEqual(rag.retrieve("5", "Science", "unrelated zebras", k=3), "")

    def test_textbook_retrieval_is_scoped_and_keeps_source_pages(self):
        science = Resource(
            title="Class Five Science", category="Textbook", class_name="5",
            subject="Science", chapter="Plants", file_path="science.pdf"
        )
        math = Resource(
            title="Class Five Mathematics", category="Textbook", class_name="5",
            subject="Mathematics", chapter="Fractions", file_path="math.pdf"
        )
        other_class = Resource(
            title="Class Six Science", category="Textbook", class_name="6",
            subject="Science", chapter="Plants", file_path="six.pdf"
        )
        db.session.add_all([science, math, other_class])
        db.session.flush()
        db.session.add_all([
            ResourceChunk(
                resource_id=science.id, class_name="5", subject="Science",
                page=4, text="Green plants make food by photosynthesis."
            ),
            ResourceChunk(
                resource_id=math.id, class_name="5", subject="Mathematics",
                page=9, text="A fraction represents part of a whole."
            ),
            ResourceChunk(
                resource_id=other_class.id, class_name="6", subject="Science",
                page=2, text="Photosynthesis is explained for class six."
            ),
        ])
        db.session.commit()

        science_result = rag.retrieve_resource_chunks(
            science.id, "5", "Science", "Plants", "photosynthesis"
        )
        self.assertEqual(len(science_result), 1)
        self.assertEqual(science_result[0]["title"], "Class Five Science")
        self.assertEqual(science_result[0]["page"], 4)
        self.assertIn("photosynthesis", science_result[0]["text"].lower())
        self.assertEqual(
            rag.retrieve_resource_chunks(math.id, "5", "Science", "Fractions", "fraction"),
            []
        )
        math_result = rag.retrieve_resource_chunks(
            math.id, "5", "Mathematics", "Fractions", "What is a fraction?"
        )
        self.assertEqual(len(math_result), 1)
        self.assertEqual(math_result[0]["page"], 9)
        self.assertIn("fraction represents", math_result[0]["text"].lower())
        self.assertNotIn("photosynthesis", math_result[0]["text"].lower())
        self.assertEqual(
            rag.retrieve_resource_chunks(
                other_class.id, "5", "Science", "Plants", "photosynthesis"
            ),
            []
        )

    def test_retrieve_is_limited_to_3000_characters(self):
        for page in range(1, 8):
            db.session.add(ResourceChunk(
                resource_id=1, class_name="5", subject="Science",
                page=page, text=("science " * 500)
            ))
        db.session.commit()
        result = rag.retrieve("5", "Science", "science", k=10)
        self.assertLessEqual(len(result), 3000)

    def test_index_resource_skips_empty_and_garbled_pages(self):
        resource = type("Resource", (), {
            "id": 1, "file_path": "test.pdf", "class_name": "5", "subject": "Science"
        })()
        with patch("services.rag.db.session.get", return_value=resource), \
             patch("services.rag.os.path.isfile", return_value=True), \
             patch("services.rag.PdfReader") as reader:
            reader.return_value.pages = [
                Mock(extract_text=Mock(return_value="")),
                Mock(extract_text=Mock(return_value="%%%%")),
                Mock(extract_text=Mock(return_value="Plants use sunlight and water. " * 20)),
            ]
            result = rag.index_resource(1)
        self.assertGreater(result, 0)

    def test_index_resource_marks_missing_pdf_as_failed(self):
        resource = Resource(
            title="Missing PDF",
            category="Textbook",
            class_name="5",
            subject="Science",
            chapter="Plants",
            file_path="missing.pdf",
        )
        db.session.add(resource)
        db.session.commit()

        self.assertEqual(rag.index_resource(resource.id), 0)
        db.session.refresh(resource)
        self.assertEqual(resource.index_status, "failed")
        self.assertIn("missing", resource.index_error.lower())


if __name__ == "__main__":
    unittest.main()
