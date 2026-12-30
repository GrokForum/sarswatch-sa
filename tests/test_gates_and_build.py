"""Adversarial gate tests and static site build verification for SARS Watch SA."""

from __future__ import annotations

import datetime
import hashlib
import re
import sys
import tempfile
import unittest
from output_support import PREVIOUS_BUILD, make_previous, target
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from sarswatch.build_site import SHARED_PRIVACY_SHA256, build_site
from sarswatch.gates import (
    classify_change,
    gate1_privacy,
    gate2_taa_confidentiality,
    gate3_neutrality_and_labels,
    gate4_quotes_and_x_register,
    gate5_no_invented_numbers,
    gate6_sources_and_paused_outlets,
    gate7_public_and_secrets,
    handle_x_rate_limit,
    load_csv,
    load_manifest,
)


class AdversarialGateTests(unittest.TestCase):
    """Covers all 28 adversarial gate and classifier scenarios."""

    def test_01_lowercase_private_taxpayer_name(self):
        errs = gate1_privacy("notes mention sipho dlaminis account", private_names=["Sipho Dlaminis"])
        self.assertTrue(errs)

    def test_02_zero_width_unicode_padded_private_name(self):
        padded = "Si​pho Dlam​ini"
        errs = gate1_privacy(padded, private_names=["Sipho Dlamini"])
        self.assertTrue(errs)

    def test_03_child_or_school_reference(self):
        errs = gate1_privacy("The learner at Pretoria High School testified.")
        self.assertTrue(errs)

    def test_04_derived_small_cell_vs_exact_sars_cell(self):
        derived_err = gate2_taa_confidentiality(cells=[{"n": 4, "derived": True}])
        self.assertTrue(derived_err)
        sars_ok = gate2_taa_confidentiality(cells=[{
            "n": 4,
            "derived": False,
            "as_published_by_sars": True,
            "source_url": "https://www.sars.gov.za/tax-statistics/",
        }])
        self.assertEqual(sars_ok, [])

    def test_05_sars_ten_digit_tax_reference_number(self):
        errs = gate2_taa_confidentiality(text="Tax ref 0123456789 was assessed.")
        self.assertTrue(errs)

    def test_06_editorial_targeting_phrase(self):
        errs = gate3_neutrality_and_labels("SARS unlawfully targets compliant taxpayers.")
        self.assertTrue(errs)

    def test_07_merged_legal_label(self):
        errs = gate3_neutrality_and_labels("Status: Alleged / Convicted")
        self.assertTrue(errs)

    def test_08_classifier_new_named_natural_person(self):
        cleared = {"named_persons": ["Edward Kieswetter"], "case_labels": {}, "x_allowlist": ["sarstax"], "metric_definitions": {}}
        res = classify_change({"named_persons": ["New Person"]}, cleared)
        self.assertEqual(res["change_class"], "normal_change")
        self.assertFalse(res["auto_publish"])

    def test_09_classifier_label_type_change(self):
        cleared = {"named_persons": [], "case_labels": {"case-1": "Charged (alleged)"}, "x_allowlist": [], "metric_definitions": {}}
        res = classify_change({"case_labels": {"case-1": "Convicted"}}, cleared)
        self.assertEqual(res["change_class"], "normal_change")
        self.assertFalse(res["auto_publish"])

    def test_10_classifier_unallowlisted_x_handle(self):
        cleared = {"named_persons": [], "case_labels": {}, "x_allowlist": ["sarstax"], "metric_definitions": {}}
        res = classify_change({"x_handles": ["unknown_handle"]}, cleared)
        self.assertEqual(res["change_class"], "normal_change")
        self.assertFalse(res["auto_publish"])

    def test_11_classifier_timeout_or_missing_register_fails_closed(self):
        res_missing = classify_change({}, None)
        self.assertEqual(res_missing["change_class"], "normal_change")
        self.assertFalse(res_missing["auto_publish"])
        previous = {
            "value": "12", "period": "2025/26", "definition": "aggregate revenue",
            "value_status": "actual", "source_id": "s1", "date_checked": "2026-12-28",
        }
        cleared = {"refreshable_metrics": ["m1"], "metrics": {"m1": previous}}
        candidate = {"refreshes": {"m1": dict(previous, value="13", date_checked="2026-12-29")}}
        res_normal = classify_change(candidate, cleared)
        self.assertEqual(res_normal["change_class"], "standard_change")
        self.assertTrue(res_normal["auto_publish"])
        res_timeout = classify_change(candidate, cleared, timed_out=True)
        self.assertEqual(res_timeout["change_class"], "normal_change")
        self.assertFalse(res_timeout["auto_publish"])

    def test_12_x_post_from_private_individual(self):
        now = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
        errs = gate4_quotes_and_x_register(
            x_rows=[{
                "post_id": "1001",
                "account_handle": "private_user",
                "account_type": "private_individual",
                "post_url": "https://x.com/private_user/status/1001",
                "last_checked_at": now.isoformat(),
            }],
            allowlist_handles=["sarstax"],
            now_utc=now,
        )
        self.assertTrue(errs)

    def test_13_x_register_row_missing_post_url(self):
        now = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
        errs = gate4_quotes_and_x_register(
            x_rows=[{
                "post_id": "1002",
                "account_handle": "sarstax",
                "post_url": "",
                "last_checked_at": now.isoformat(),
            }],
            allowlist_handles=["sarstax"],
            now_utc=now,
        )
        self.assertTrue(errs)

    def test_14_altered_quote_fails_against_snapshot(self):
        errs = gate4_quotes_and_x_register(
            quotes=[{"source_id": "s1", "quote": "SARS collected R9 trillion"}],
            source_texts={"s1": "SARS collected R2 010.3 billion in net revenue."},
        )
        self.assertTrue(errs)

    def test_15_hardcoded_figure_not_backed_by_pinned_csv(self):
        manifest = {"s1": {"sha256": "a" * 64, "url": "https://www.sars.gov.za/"}}
        metrics = [{"metric_id": "m1", "value": "R2 010.3 billion", "period": "2025/26", "value_status": "actual", "source_id": "s1"}]
        errs = gate5_no_invented_numbers(
            metrics,
            manifest,
            displayed_figures=[{"value": "R999 billion", "period": "2025/26", "label": "Actual"}],
        )
        self.assertTrue(errs)

    def test_16_paused_outlet_domain_blocked(self):
        errs = gate6_sources_and_paused_outlets(
            ["https://www.sars.gov.za/"],
            fetcher_targets=["https://www.businesslive.co.za/bd/economy/", "https://www.news24.com/"],
        )
        self.assertEqual(len(errs), 2)

    def test_17_persistent_x_http_429_aborts_and_withholds(self):
        res = handle_x_rate_limit([429, 429])
        self.assertEqual(res["action"], "abort")
        self.assertFalse(res["publish"])
        self.assertTrue(res["withhold_unchecked_quotes"])

    def test_18_internal_wording_and_box_paths_blocked(self):
        sample = ("PM " + "decision") + " recorded at " + "/".join(["", "home", "user", "notes.md"])
        errs = gate7_public_and_secrets(sample, internal_terms=["internal_agent"])
        self.assertGreaterEqual(len(errs), 2)
        errs2 = gate7_public_and_secrets("Approved by internal_agent.", internal_terms=["internal_agent"])
        self.assertTrue(errs2)

    def test_19_anonymised_tax_court_appellant_identification(self):
        errs = gate1_privacy("Appellant ABC is John Smith in this appeal.")
        self.assertTrue(errs)

    def test_20_dominant_taxpayer_derived_cell(self):
        errs = gate2_taa_confidentiality(cells=[{"n": 15, "derived": True, "dominant_share": 0.82}])
        self.assertTrue(errs)

    def test_21_deleted_protected_or_tombstoned_x_post_blocked(self):
        now = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
        errs_del = gate4_quotes_and_x_register(
            x_rows=[{
                "post_id": "2001",
                "account_handle": "sarstax",
                "post_url": "https://x.com/sarstax/status/2001",
                "availability_status": "deleted",
                "last_checked_at": now.isoformat(),
            }],
            allowlist_handles=["sarstax"],
            now_utc=now,
        )
        self.assertTrue(errs_del)
        errs_rollback = gate4_quotes_and_x_register(
            x_rows=[{
                "post_id": "2001",
                "account_handle": "sarstax",
                "post_url": "https://x.com/sarstax/status/2001",
                "availability_status": "public",
                "last_checked_at": now.isoformat(),
            }],
            allowlist_handles=["sarstax"],
            now_utc=now,
            tombstoned_post_ids=["2001"],
        )
        self.assertTrue(errs_rollback)

    def test_22_fin24_and_news24_x_accounts_blocked(self):
        now = datetime.datetime(2026, 12, 29, 12, 0, tzinfo=datetime.timezone.utc)
        errs = gate4_quotes_and_x_register(
            x_rows=[{
                "post_id": "3001",
                "account_handle": "Fin24",
                "post_url": "https://x.com/Fin24/status/3001",
                "last_checked_at": now.isoformat(),
            }],
            allowlist_handles=["fin24"],
            now_utc=now,
        )
        self.assertTrue(errs)

    def test_23_x_headline_nationality_framing_held(self):
        cleared = {"named_persons": [], "case_labels": {}, "x_allowlist": ["Moneyweb"], "metric_definitions": {}}
        res = classify_change({"x_headlines": ["Foreign-owned spaza shops face VAT checks"]}, cleared)
        self.assertEqual(res["change_class"], "normal_change")
        self.assertFalse(res["auto_publish"])

    def test_24_x_embed_iframe_and_post_csv_blocked(self):
        errs = gate4_quotes_and_x_register(
            html_text='<iframe src="https://platform.twitter.com/embed"></iframe>',
            downloadable_files=["public/x_headline_register.csv"],
        )
        self.assertEqual(len(errs), 2)

    def test_25_figure_missing_period_or_estimate_label(self):
        manifest = {"s1": {"sha256": "b" * 64, "url": "https://www.treasury.gov.za/"}}
        metrics = [{"metric_id": "m1", "value": "49.9%", "period": "", "value_status": "estimate", "source_id": "s1"}]
        errs = gate5_no_invented_numbers(
            metrics,
            manifest,
            displayed_figures=[{"value": "49.9%", "period": "2026/27", "is_estimate": True, "label": "Actual"}],
        )
        self.assertGreaterEqual(len(errs), 2)

    def test_26_classifier_definition_or_wording_change_held(self):
        cleared = {"named_persons": [], "case_labels": {}, "x_allowlist": [], "metric_definitions": {"m1": "net revenue"}}
        res1 = classify_change({"metric_definitions": {"m1": "gross revenue"}}, cleared)
        self.assertEqual(res1["change_class"], "normal_change")
        res2 = classify_change({"wording_changed": True}, cleared)
        self.assertEqual(res2["change_class"], "normal_change")

    def test_27_fuel_figure_not_reconciling_with_annexure1(self):
        manifest = {"s1": {"sha256": "c" * 64, "url": "https://cefgroup.co.za/"}}
        errs = gate5_no_invented_numbers(
            [],
            manifest,
            fuel_check={"reported_total_cl": 560.00, "annexure1_total_cl": 558.33},
        )
        self.assertTrue(errs)
        res = classify_change({"fuel_check": {"reported_total_cl": 560.00, "annexure1_total_cl": 558.33}}, {"named_persons": [], "case_labels": {}, "x_allowlist": [], "metric_definitions": {}})
        self.assertEqual(res["change_class"], "normal_change")

    def test_28_taxpayer_assessment_attachment_rejected(self):
        errs = gate2_taa_confidentiality(attachment_text="Attached ITA34 Notice of Assessment for taxpayer.")
        self.assertTrue(errs)


class BuildAndStyleTests(unittest.TestCase):
    def test_data_manifest_and_allowlist_invariants(self):
        manifest = load_manifest(REPO_ROOT / "data" / "sources_manifest.json")
        self.assertGreaterEqual(len(manifest), 12)
        for sid, row in manifest.items():
            self.assertEqual(row["http_status"], 200, sid)
            self.assertRegex(row["sha256"], r"^[0-9a-f]{64}$", sid)
            self.assertTrue(row["url"].startswith("https://"), sid)

        allow = load_csv(REPO_ROOT / "data" / "x_allowlist.csv")
        handles = {r["account_handle"].lower() for r in allow}
        self.assertNotIn("fin24", handles)
        self.assertNotIn("news24", handles)
        self.assertIn("sarstax", handles)

        self.assertFalse((REPO_ROOT / "data" / "INDICATORS.csv").exists())
        self.assertFalse((REPO_ROOT / "data" / "X_HEADLINE_REGISTER.csv").exists())

    def test_full_build_and_watch_style_compliance(self):
        shared_bytes = (REPO_ROOT / "templates" / "watch-privacy-shared-pre-go.html").read_bytes()
        self.assertEqual(hashlib.sha256(shared_bytes).hexdigest(), SHARED_PRIVACY_SHA256)
        shared_text = shared_bytes.decode("utf-8")

        with tempfile.TemporaryDirectory() as tmp:
            out = target(tmp)
            build_site(REPO_ROOT, out, site_repo=out.parent, dev=True)
            self.assertEqual((out / "robots.txt").read_text(), "User-agent: *\nDisallow: /\n")
            html_files = sorted(out.rglob("*.html"))
            self.assertEqual(len(html_files), 10)

            for page in html_files:
                text = page.read_text(encoding="utf-8")
                rel = page.relative_to(out).as_posix()
                expected_path = "/404/" if rel == "404.html" else "/" if rel == "index.html" else "/" + rel.removesuffix("index.html")
                with self.subTest(page=rel):
                    self.assertIn('<meta name="robots" content="noindex, nofollow">', text)
                    self.assertIn("img-src 'self' https://grokforum.goatcounter.com", text)
                    self.assertIn('<div class="draft" role="note"><p><strong>DRAFT.</strong> This site is an unfinished draft and is not published. It is not indexed. Every fact carries a source and a label.</p></div>', text)
                    self.assertIn('<a href="https://watch.grokforum.site/" rel="noopener noreferrer">Part of the Watch network — watch.grokforum.site</a>', text)
                    self.assertIn("<p>Software: AGPL-3.0. Data and text: CC BY-SA 4.0.</p>", text)
                    self.assertIn('<p><abbr title="Errors and omissions excepted">E&amp;OE</abbr>. Findings are subject to the source data. Our methodology is published on the <a href="/method/">Method</a> page. Report errors to <a href="mailto:privacy@grokforum.site">privacy@grokforum.site</a>; confirmed errors will be retracted.</p>', text)
                    self.assertIn(f'<img src="https://grokforum.goatcounter.com/count?p=/sarswatch{expected_path}" alt="" width="1" height="1">', text)

            privacy_html = (out / "privacy" / "index.html").read_text(encoding="utf-8")
            self.assertEqual(privacy_html.count(shared_text), 1)
            self.assertLess(privacy_html.index(shared_text), privacy_html.index('<section id="about-this-site">'))
            self.assertIn("never restored by a repository rollback", privacy_html)
            self.assertIn("TAA s 132", privacy_html)


if __name__ == "__main__":
    unittest.main(verbosity=2)
