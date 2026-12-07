import json
import unittest
from unittest.mock import Mock, patch

from flask import Flask

from services import ai_service


class AIFeatureTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["AI_DEMO_MODE"] = False
        self.app_context = self.app.app_context()
        self.app_context.push()
        self.client = Mock()
        self.client.close = Mock()
        self.context_text = (
            "[Page 2]\nPlants use sunlight, water and carbon dioxide to make food. "
            "This process releases oxygen and helps the plant grow."
        )

    def tearDown(self):
        self.app_context.pop()

    def test_generate_summary_and_worksheet(self):
        worksheet = {
            "title": "Science Worksheet",
            "instructions": "Answer all questions.",
            "questions": [{"number": i, "question": "Question", "answer": "Answer"} for i in range(1, 6)],
            "answer_key": ["Answer"] * 5,
        }
        with patch.object(ai_service, "_client", return_value=(self.client, "test-model")), \
             patch.object(ai_service, "_generate", side_effect=["Summary text", json.dumps(worksheet)]):
            summary = ai_service.generate_summary("5", "Science", "Plants", "en", "Plant context")
            generated = ai_service.generate_worksheet("5", "Science", "Plants", 5, "en", "Plant context")
        self.assertEqual(summary, "Summary text")
        self.assertEqual(len(generated["questions"]), 5)

    def test_generate_flashcards_requires_exactly_eight_valid_cards(self):
        cards = [
            {"question": "Q{}".format(i), "answer": "A{}".format(i), "source_page": 2}
            for i in range(8)
        ]
        with patch.object(ai_service, "_client", return_value=(self.client, "test-model")), \
             patch.object(ai_service, "_generate", return_value=json.dumps(cards)):
            result = ai_service.generate_flashcards(
                "5", "Science", "Plants", "en", self.context_text
            )
        self.assertEqual(len(result), 8)
        self.assertTrue(all(
            set(card) == {"question", "answer", "source_page"}
            for card in result
        ))

    def test_generate_flashcards_rejects_malformed_and_wrong_size_json(self):
        for text in ("not json", json.dumps([{"question": "Q"}] * 7)):
            with self.subTest(text=text[:20]):
                with patch.object(ai_service, "_client", return_value=(self.client, "test-model")), \
                     patch.object(ai_service, "_generate", return_value=text):
                    with self.assertRaises(ai_service.AIError):
                        ai_service.generate_flashcards(
                            "5", "Science", "Plants", "en", self.context_text
                        )

    def test_demo_flashcards_are_not_reported_as_real_results(self):
        self.app.config["AI_DEMO_MODE"] = True
        with self.assertRaises(ai_service.AIError):
            ai_service.generate_flashcards(
                "5", "Science", "Plants", "en", self.context_text
            )

    def test_flashcard_source_page_must_exist_in_retrieved_context(self):
        cards = [
            {"question": "Q", "answer": "A", "source_page": 9}
            for _ in range(8)
        ]
        with patch.object(ai_service, "_client", return_value=(self.client, "test-model")), \
             patch.object(ai_service, "_generate", return_value=json.dumps(cards)):
            with self.assertRaises(ai_service.AIError):
                ai_service.generate_flashcards(
                    "5", "Science", "Plants", "en", self.context_text
                )


if __name__ == "__main__":
    unittest.main()
