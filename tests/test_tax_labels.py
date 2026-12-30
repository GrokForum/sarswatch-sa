import tempfile
import unittest
from pathlib import Path

from sarswatch import build_site as builder
from sarswatch import gates
from output_support import target

ROOT = Path(__file__).resolve().parents[1]


class TaxLabelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = target(cls.tmp.name)
        builder.build_site(ROOT, cls.out, site_repo=cls.out.parent)
        cls.metrics = {r["metric_id"]: r for r in gates.load_csv(ROOT / "data/metrics.csv")}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_vat_total_is_labelled_as_total_domestic_vat(self):
        text = "companies and close corporations made 93.9% of Domestic VAT payments; total Domestic VAT collections were R604.0 billion"
        self.assertIn(text, self.metrics["tb_vat_vendors"]["value"])
        page = (self.out / "tax-base/index.html").read_text(encoding="utf-8")
        self.assertIn(text, page)
        self.assertNotIn("Domestic VAT (R604.0 billion)", page)

    def test_income_tax_share_names_registered_individuals(self):
        bands = gates.load_csv(ROOT / "data/pit_bands.csv")
        total = next(r for r in bands if r["row_kind"] == "total_above_threshold")
        self.assertEqual(total["individuals_count"], "8337861")
        value = self.metrics["tb_pit_above_1m"]["value"]
        self.assertIn("7.7% of registered individuals above the tax threshold (645 176 of 8 337 861)", value)
        self.assertIn(
            "12.8% of registered individuals above the tax threshold (1 068 962 of 8 337 861)",
            self.metrics["tb_pit_above_750k"]["value"],
        )
        home = (self.out / "index.html").read_text(encoding="utf-8")
        page = (self.out / "tax-base/index.html").read_text(encoding="utf-8")
        self.assertIn(value, home)
        self.assertIn(value, page)
        self.assertIn("Share of registered individuals above the tax threshold (%)", page)
        for path in list(self.out.rglob("*.html")) + list((ROOT / "data").iterdir()):
            text = path.read_text(encoding="utf-8").lower()
            self.assertNotIn("% of taxpayers", text, str(path))
            self.assertNotIn("share of taxpayers", text, str(path))
            self.assertNotIn("above-threshold taxpayers", text, str(path))
