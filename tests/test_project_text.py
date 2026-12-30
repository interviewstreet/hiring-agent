import unittest

from models import JSONResume
from transform import convert_json_resume_to_text


class ProjectTextTest(unittest.TestCase):
    def test_technologies_and_distinct_skills_stay_with_the_project(self):
        resume = JSONResume(
            projects=[
                {
                    "name": "Stream",
                    "technologies": ["Rust", "Kafka"],
                    "skills": ["rust", " Kafka ", "Testing"],
                },
                {"name": "CLI", "skills": ["Rust"]},
            ]
        )
        text = convert_json_resume_to_text(resume)
        self.assertIn("   Technologies: Rust, Kafka\n   Skills: Testing", text)
        self.assertIn("2. CLI\n   Skills: Rust", text)

    def test_empty_lists_add_no_labels(self):
        text = convert_json_resume_to_text(
            JSONResume(projects=[{"name": "CLI", "technologies": [" "]}])
        )
        self.assertNotIn("Technologies:", text)
        self.assertNotIn("Skills:", text)
