import re
import tempfile
import unittest
from output_support import PREVIOUS_BUILD, make_previous, target
from pathlib import Path

from sarswatch.build_site import build_site
from sarswatch.gates import gate5_no_invented_numbers, load_csv, load_manifest

ROOT = Path(__file__).resolve().parents[1]

class SourceAndWordingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        out = target(cls.tmp.name)
        build_site(ROOT, out, site_repo=out.parent, dev=True)
        cls.pages = {p.relative_to(out).as_posix(): p.read_text(encoding="utf-8") for p in out.rglob("*.html")}
        cls.manifest = load_manifest(ROOT / "data" / "sources_manifest.json")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_home_card_has_dated_source_and_checked_date(self):
        home = self.pages["index.html"]
        cards = re.findall(r'<div class="card">(.*?)</div>', home, re.S)
        self.assertEqual(len(cards), 6)
        urls = {s["url"] for s in self.manifest.values()}
        month = r"(?:January|February|March|April|May|June|July|August|September|October|November|December|20\d\d/\d\d)"
        for card in cards:
            with self.subTest(card=card):
                links = re.findall(r'<a href="([^"]+)"[^>]*>(.*?)</a>', card)
                self.assertEqual(len(links), 1)
                url, label = links[0]
                self.assertIn(url, urls)
                self.assertRegex(label, month)
                self.assertIn("Checked 2026-12-29", card)

    def test_disclaimer_follows_main_heading(self):
        for name in ("index.html", "tax-base/index.html", "enforcement/index.html",
                     "headlines/index.html", "governance/index.html", "method/index.html"):
            with self.subTest(page=name):
                self.assertIn("</h1>\n<p>SARS Watch publishes figures released by SARS", self.pages[name])
                self.assertEqual(self.pages[name].count("SARS Watch does not accuse SARS or any person"), 1)

    def test_source_links_and_table_sources(self):
        old = ["Parliamentary reply NW4740 (PMG)", "Parliamentary reply NW1165 (PMG)",
               ">SARS Track and Trace Media Release<", "National Treasury Budget Review 2026, Chapter 4, Table 4.5",
               "Presidency Nugent Report"]
        for name, text in self.pages.items():
            for phrase in old:
                self.assertNotIn(phrase, text, name)
        for table_page in ("tax-base/index.html", "enforcement/index.html", "governance/index.html", "headlines/index.html"):
            text = self.pages[table_page]
            for row in re.findall(r"<tr>(.*?)</tr>", text, re.S):
                if "Checked " in row:
                    self.assertRegex(row, r'<a href="https://')
                    for label in re.findall(r'<a href="https://[^"]+"[^>]*>(.*?)</a>', row):
                        if label in {"SARS Annual Reports index", "SARS Media Releases",
                                     "Office of the Tax Ombud Systemic Issues &amp; Annual Report 2025/26"}:
                            continue
                        self.assertRegex(label, r"20\d\d", (table_page, label))
        releases = load_csv(ROOT / "data" / "sars_releases.csv")
        for release in releases:
            self.assertRegex(release["publication_date"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(len(re.findall(r"Published \d{1,2} [A-Z][a-z]+ \d{4}", self.pages["headlines/index.html"])), 15)
        gov = self.pages["governance/index.html"]
        self.assertEqual(gov.count("Office of the Tax Ombud Annual Report 2025/26, via PMG"), 2)
        self.assertIn(self.manifest["presidency_nugent_report"]["url"].replace("&", "&amp;"), gov)

    def test_corrected_and_missing_figures(self):
        enf = self.pages["enforcement/index.html"]
        self.assertIn("R22.2 billion in illicit goods detained and revenue leakages prevented", enf)
        self.assertNotIn("R22.2 billion goods detained", enf)
        ombud = {r["fiscal_year"]: r for r in load_csv(ROOT / "data" / "ombud_stats.csv")}
        row = ombud["2024/25"]
        self.assertEqual(row["queries"], "13729")
        self.assertEqual(int(row["queries"]) + int(row["formal_complaints"]), int(row["contacts"]))
        self.assertEqual(self.manifest[row["source_id"]]["sha256"], "71c0b2e5c0f9fc9d30bd4848bf867a7b30622df732721014af76586bc6b53e41")
        gov = self.pages["governance/index.html"]
        gov_row = next(r for r in re.findall(r"<tr>(.*?)</tr>", gov, re.S) if "<td>2024/25</td>" in r)
        self.assertIn(">13729<", gov_row)
        self.assertIn("Not recorded here", gov_row)
        self.assertNotIn("Not published", gov_row)
        criminal = next(r for r in re.findall(r"<tr>(.*?)</tr>", enf, re.S) if "Audited criminal tax prosecutions" in r)
        self.assertIn("<td>Not available when checked</td><td>2025/26</td>", criminal)
        self.assertIn(">Not available<", criminal)
        self.assertNotIn("Not published", criminal)

    def test_x_register_without_collection(self):
        text = self.pages["headlines/index.html"]
        self.assertIn('<h2 id="x-register">', text)
        row = next(r for r in re.findall(r"<tr>(.*?)</tr>", text, re.S) if "X warning-headline register count" in r)
        for phrase in ("No posts collected", "No figures yet", "No source: collection has not started.", "Collection has not started."):
            self.assertIn(phrase, row)
        self.assertNotIn("<a ", row)
        self.assertNotIn("Not published", row)
        metrics = load_csv(ROOT / "data" / "metrics.csv")
        x = next(r for r in metrics if r["metric_id"] == "hl_x_headline_register")
        self.assertEqual(gate5_no_invented_numbers([x], self.manifest), [])
        self.assertTrue(gate5_no_invented_numbers([dict(x, value="12")], self.manifest))

    def test_small_cell_explanation_and_public_wording(self):
        for name in ("privacy/index.html", "method/index.html"):
            text = self.pages[name]
            self.assertRegex(text, r"(?i)section 69")
            self.assertTrue("good practice" in text or "own precaution" in text)
        pattern = re.compile(r"\b(?:pinned|allowlisted|allowlist|fail-closed|validation gates|standard and normal changes)\b", re.I)
        for name, text in self.pages.items():
            self.assertIsNone(pattern.search(text), name)
            for sid in self.manifest:
                self.assertNotIn(">" + sid + "<", text, name)
