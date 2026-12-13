import unittest

from worker import (
    extract_pairs_from_structured,
    infer_assignment,
    validate_report,
)


class ExtractionTests(unittest.TestCase):
    def test_chartjs_pairs(self):
        snapshot = {
            "charts": [{
                "kind": "chartjs",
                "labels": ["D01", "D02", "D03"],
                "datasets": [{"label": "Revenue", "data": [1200, 1450, 999]}],
            }]
        }
        self.assertEqual(
            extract_pairs_from_structured(snapshot),
            {"D01": 1200, "D02": 1450, "D03": 999},
        )

    def test_plotly_pairs(self):
        snapshot = {
            "charts": [{
                "kind": "plotly",
                "traces": [{"name": "Revenue", "x": ["D01", "D02"], "y": [15, 25]}],
            }]
        }
        self.assertEqual(
            extract_pairs_from_structured(snapshot),
            {"D01": 15, "D02": 25},
        )

    def test_assignment_id(self):
        snapshot = {
            "assignmentMatches": ["STUDENT-ABC"],
            "bodyText": "Assignment: STUDENT-ABC",
        }
        self.assertEqual(infer_assignment(snapshot), "STUDENT-ABC")

    def test_valid_report(self):
        report = validate_report("STUDENT-ABC", {"D01": 1200, "D02": 1450})
        self.assertEqual(set(report), {"assignment", "values"})
        self.assertEqual(report["values"]["D02"], 1450)

    def test_missing_date_rejected(self):
        with self.assertRaises(ValueError):
            validate_report("STUDENT-ABC", {"D01": 1200, "D03": 999})

    def test_missing_assignment_rejected(self):
        with self.assertRaises(ValueError):
            validate_report(None, {"D01": 1200})

    def test_non_integer_revenue_rejected(self):
        with self.assertRaises(ValueError):
            validate_report("STUDENT-ABC", {"D01": 12.5})


if __name__ == "__main__":
    unittest.main()
