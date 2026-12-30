import unittest
from unittest.mock import Mock, patch

from models import OpenAICompatibleProvider


class ProviderContentTest(unittest.TestCase):
    def chat(self, choice):
        response = Mock(status_code=200)
        response.json.return_value = {"choices": [choice]}
        provider = OpenAICompatibleProvider("http://localhost:11434/v1")
        with patch("requests.post", return_value=response):
            return provider.chat("gemma4:latest", [])

    def test_empty_content_reports_reason(self):
        for value in (None, "", "  "):
            with self.subTest(value=value), self.assertRaisesRegex(
                ValueError, "finish_reason=content_filter"
            ):
                self.chat(
                    {"message": {"content": value}, "finish_reason": "content_filter"}
                )

    def test_blank_text_without_a_reason(self):
        with self.assertRaisesRegex(ValueError, "No usable text"):
            self.chat({"message": {"content": "   "}})

    def test_length_rejects_partial_text(self):
        with self.assertRaisesRegex(ValueError, "truncated.*length"):
            self.chat({"message": {"content": '{"score":'}, "finish_reason": "length"})

    def test_valid_content_without_finish_reason_is_unchanged(self):
        self.assertEqual(
            self.chat({"message": {"content": " ok "}})["message"]["content"], " ok "
        )
