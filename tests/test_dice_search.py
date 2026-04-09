import unittest
from datetime import date

from dice_easy_apply.parsing import extract_wizard_url, is_within_days


class DiceSearchTests(unittest.TestCase):
    def test_extract_wizard_url_when_present(self):
        html = '<div data-url="/job-applications/abc123/wizard"></div>'
        self.assertEqual(
            extract_wizard_url(html),
            "https://www.dice.com/job-applications/abc123/wizard",
        )

    def test_extract_wizard_url_when_missing(self):
        self.assertIsNone(extract_wizard_url("<html></html>"))

    def test_is_within_days_accepts_relative_labels(self):
        self.assertTrue(is_within_days("Just posted", 1, current_date=date(2026, 3, 20)))
        self.assertTrue(is_within_days("2 days ago", 3, current_date=date(2026, 3, 20)))
        self.assertFalse(is_within_days("4 days ago", 3, current_date=date(2026, 3, 20)))

    def test_is_within_days_handles_explicit_dates(self):
        current = date(2026, 3, 20)
        self.assertTrue(is_within_days("Mar 19, 2026", 3, current_date=current))
        self.assertFalse(is_within_days("March 10, 2026", 3, current_date=current))


if __name__ == "__main__":
    unittest.main()
