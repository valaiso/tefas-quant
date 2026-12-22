"""Kişisel Portföy PDF'i (scripts/portfolio_pdf.py): taşan sayfa için Actions uyarısı (tarayıcı ve ağ gerekmez)."""
import unittest

import tests  # noqa: F401
import portfolio_pdf as pp


class FitWarnings(unittest.TestCase):
    def test_no_warning_when_every_page_fits(self):
        self.assertEqual(pp.fit_warnings([0, 0, 0, 0]), [])

    def test_warning_names_the_page_and_the_overflow(self):
        out = pp.fit_warnings([0, 33, 0])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].startswith("::warning "))
        self.assertIn("Sayfa 2", out[0])
        self.assertIn("33 px", out[0])


if __name__ == "__main__":
    unittest.main()
