import csv
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from models import JSONResume  # noqa: E402
from transform import (  # noqa: E402
    transform_evaluation_response,
    write_evaluation_row,
)


class ColumnSetTests(unittest.TestCase):
    def _row(self, resume_data):
        return transform_evaluation_response(
            file_name="cv.pdf",
            resume_data=resume_data,
            github_data=None,
            evaluation=None,
            role=None,
        )

    def test_resume_without_basics_keeps_the_basics_columns(self):
        with_basics = self._row(JSONResume(basics={"name": "A", "profiles": []}))
        without_basics = self._row(JSONResume(work=[{"name": "X"}]))

        self.assertEqual(list(with_basics), list(without_basics))
        for column in ("name", "email", "phone", "location", "summary"):
            self.assertEqual("", without_basics[column])
        for prefix in ("github", "linkedin", "twitter", "dev", "behance"):
            self.assertEqual("", without_basics[f"{prefix}_url"])
            self.assertEqual("", without_basics[f"{prefix}_username"])

    def test_location_joins_only_the_extracted_parts(self):
        city_only = self._row(
            JSONResume(basics={"name": "A", "location": {"city": "Pune"}})
        )
        country_only = self._row(
            JSONResume(basics={"name": "A", "location": {"countryCode": "IN"}})
        )
        both = self._row(
            JSONResume(
                basics={
                    "name": "A",
                    "location": {"city": "Pune", "region": "MH"},
                }
            )
        )

        self.assertEqual("Pune", city_only["location"])
        self.assertEqual("", country_only["location"])
        self.assertEqual("Pune, MH", both["location"])


class AppendRowTests(unittest.TestCase):
    def test_append_reuses_the_header_the_file_was_created_with(self):
        first = {"file_name": "a.pdf", "name": "A", "total_score": 10}
        # A row that lost a key must still land under its own columns.
        second = {"file_name": "b.pdf", "total_score": 7}

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "resume_evaluations_intern.csv"
            write_evaluation_row(str(csv_path), first)
            write_evaluation_row(str(csv_path), second)

            with open(csv_path, newline="", encoding="utf-8") as handle:
                rows = list(csv.reader(handle))

        self.assertEqual(["file_name", "name", "total_score"], rows[0])
        self.assertEqual(["a.pdf", "A", "10"], rows[1])
        self.assertEqual(["b.pdf", "", "7"], rows[2])

    def test_first_write_creates_the_header_once(self):
        row = {"file_name": "a.pdf", "name": "A"}

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "resume_evaluations_intern.csv"
            write_evaluation_row(str(csv_path), row)
            write_evaluation_row(str(csv_path), row)

            with open(csv_path, newline="", encoding="utf-8") as handle:
                rows = list(csv.reader(handle))

        self.assertEqual(["file_name", "name"], rows[0])
        self.assertEqual(3, len(rows))


if __name__ == "__main__":
    unittest.main()
