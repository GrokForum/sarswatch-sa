import html
import unittest
from pathlib import Path

from sarswatch.gates import load_csv

ROOT = Path(__file__).resolve().parents[1]


class DataTextTests(unittest.TestCase):
    def test_enforcement_definition_matches_recorded_outcome(self):
        rows = {r["metric_id"]: r for r in load_csv(ROOT / "data/metrics.csv")}
        row = rows["en_illicit_five_year"]
        phrase = "illicit goods detained and revenue leakages prevented"
        self.assertIn(phrase, row["definition"])
        self.assertIn("R22.2 billion in " + phrase, row["value"])

    def test_release_titles_are_plain_text(self):
        rows = load_csv(ROOT / "data/sars_releases.csv")
        expected = "SARS clarifies implementation of China" + chr(0x2019) + "s Zero-Tariff Export Scheme"
        self.assertIn(expected, [r["title"] for r in rows])
        for path in sorted((ROOT / "data").iterdir()):
            text = path.read_text(encoding="utf-8")
            self.assertEqual(html.unescape(text), text, path.name)
