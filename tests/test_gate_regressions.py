import csv
import datetime
import json
import os
import shutil
import tempfile
import unittest
from output_support import PREVIOUS_BUILD, make_previous, target
from pathlib import Path
from unittest import mock

from sarswatch import build_site as builder
from sarswatch import gates

ROOT = Path(__file__).resolve().parents[1]


def contents(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


class GateRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        for name in ("data", "templates", "source-extracts"):
            shutil.copytree(ROOT / name, self.repo / name)
        self.out = target(self.base)
        make_previous(self.out)
        self.manifest = gates.load_manifest(self.repo / "data" / "sources_manifest.json")

    def edit_csv(self, name, change):
        path = self.repo / "data" / name
        with path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        change(rows)
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def edit_manifest(self, change):
        path = self.repo / "data" / "sources_manifest.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data["sources"])
        path.write_text(json.dumps(data), encoding="utf-8")

    def previous(self):
        self.assertEqual(contents(self.out), PREVIOUS_BUILD)

    def blocked(self, pattern=None, **kwargs):
        with self.assertRaisesRegex(ValueError, pattern or ".+"):
            builder.build_site(self.repo, self.out, **({"dev": True} | kwargs))
        self.previous()

    def injected_page(self, text):
        original = builder.render_page
        count = 0

        def render(**kwargs):
            nonlocal count
            count += 1
            result = original(**kwargs)
            if count == 3:
                result = result.replace("</main>", "<p>" + text + "</p></main>")
            return result
        return mock.patch.object(builder, "render_page", side_effect=render)

    def private_file(self, names=("Synthetic Example Person",), terms=("Synthetic Internal Phrase",)):
        path = self.base / "private-filter.json"
        path.write_text(json.dumps({"private_names": list(names), "internal_terms": list(terms)}), encoding="utf-8")
        return path

    def metric(self, **changes):
        row = {"metric_id": "m1", "value": "12", "period": "2025/26", "value_status": "actual", "source_id": "s1"}
        row.update(changes)
        return row

    def post(self, **changes):
        now = datetime.datetime(2026, 12, 29, 12, tzinfo=datetime.timezone.utc)
        row = {
            "post_id": "1003", "account_handle": "sarstax", "account_type": "official",
            "post_url": "https://x.com/sarstax/status/1003", "availability_status": "public",
            "last_checked_at": now.isoformat(),
        }
        row.update(changes)
        return row

    def check_post(self, row):
        return gates.gate4_quotes_and_x_register(
            x_rows=[row], allowlist_handles=["sarstax"],
            now_utc=datetime.datetime(2026, 12, 29, 12, tzinfo=datetime.timezone.utc),
        )

    def test_gate7_failure_preserves_previous_output(self):
        with self.injected_page("drafting" + " note"):
            self.blocked("Gate 7")

    def test_write_failure_preserves_previous_output(self):
        original = Path.write_text
        count = 0

        def fail(path, *args, **kwargs):
            nonlocal count
            count += 1
            if count == 4:
                raise OSError("synthetic write failure")
            return original(path, *args, **kwargs)

        with mock.patch.object(Path, "write_text", fail):
            with self.assertRaisesRegex(OSError, "synthetic write failure"):
                builder.build_site(self.repo, self.out, dev=True)
        self.previous()
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["repo", "sarswatch-site"])

    def test_swap_failure_preserves_previous_output(self):
        with mock.patch.object(builder, "_swap_directories", side_effect=OSError("synthetic swap failure")):
            with self.assertRaisesRegex(OSError, "synthetic swap failure"):
                builder.build_site(self.repo, self.out, dev=True)
        self.previous()

    def test_success_replaces_complete_output(self):
        written = builder.build_site(self.repo, self.out, dev=True)
        self.assertTrue(all(p.is_file() and self.out in p.parents for p in written))
        self.assertNotEqual((self.out / "index.html").read_bytes(), PREVIOUS_BUILD["index.html"])
        self.assertTrue((self.out / "404.html").is_file())
        self.assertEqual(sorted(p.name for p in self.base.iterdir()), ["repo", "sarswatch-site"])

    def test_encoded_internal_wording_is_normalised(self):
        zw = "\u200b"
        cases = [
            "&#80;M " + "decision",
            "&#47;ho" + "me&#47;user&#47;notes",
            "draft" + zw + "ing note",
            "ｐｉｌｏｔ",
            "dra<b>fting</b>" + " note",
            "&amp;#80;M " + "decision",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertTrue(gates.gate7_public_and_secrets(text), text)

    def test_internal_identifiers_and_paths_are_blocked(self):
        cases = [
            "ask-" + "abc123",
            "GO " + "SITE-12",
            "Wave " + "2",
            "pil" + "ot",
            "Phase " + "3",
            "RFC-" + "ABC-123",
            "~" + "/" + "notes.txt",
            "$" + "HOME/notes.txt",
            "$" + "{HOME}/notes.txt",
        ]
        for text in cases:
            with self.subTest(text=text):
                self.assertTrue(gates.gate7_public_and_secrets(text), text)
        self.assertEqual(gates.gate7_public_and_secrets("Go to the Home page. SARS published its annual report."), [])

    def test_build_loads_private_internal_terms(self):
        path = self.private_file(terms=["Synthetic Assistant"])
        with self.injected_page("Synthetic Assistant"):
            self.blocked("Gate 7", private_lists=path)
        with self.injected_page(builder.GENERIC_INTERNAL_TERMS[0]):
            self.blocked("Gate 7")
        with mock.patch.dict(os.environ, {"SARSWATCH_PRIVATE_LISTS": str(path)}):
            with self.injected_page("Synthetic Assistant"):
                self.blocked("Gate 7")
        self.edit_csv("sars_releases.csv", lambda rows: rows[-1].update(title="Synthetic Assistant"))
        self.blocked("Gate 7", private_lists=path)
        with self.assertRaises(FileNotFoundError):
            builder.build_site(self.repo, self.out, private_lists=self.base / "missing.json", dev=True)

    def refresh(self):
        old = {
            "value": "12", "period": "2025/26", "definition": "aggregate revenue",
            "value_status": "actual", "source_id": "s1", "date_checked": "2026-12-28",
        }
        cleared = {"refreshable_metrics": ["m1"], "metrics": {"m1": old}}
        new = dict(old, value="13", date_checked="2026-12-29")
        return {"refreshes": {"m1": new}}, cleared

    def test_classifier_allows_only_explicit_same_shape_refresh(self):
        candidate, cleared = self.refresh()
        result = gates.classify_change(candidate, cleared)
        self.assertEqual(result, {"change_class": "standard_change", "auto_publish": True, "reasons": []})

    def test_classifier_defaults_to_normal_change(self):
        candidate, cleared = self.refresh()
        row = candidate["refreshes"]["m1"]
        renamed = dict(row)
        renamed["amount"] = renamed.pop("value")
        cases = [
            {},
            {"case_labels": {"new-case": "Charged (alleged)"}},
            {"metric_definitions": {"new-metric": "new definition"}},
            {"value": "13"},
            {"claim": "A changed statement"},
            {"refreshes": {"m2": row}},
            {"refreshes": {"m1": renamed}},
            {"refreshes": {"m1": dict(row, extra="x")}},
            {"refreshes": {"m1": dict(row, period="2026/27")}},
            {"refreshes": {"m1": dict(row, value="A changed claim")}},
            {"refreshes": {"m1": dict(row, value=13)}},
            {"refreshes": None},
            [],
        ]
        for item in cases:
            with self.subTest(candidate=item):
                result = gates.classify_change(item, cleared)
                self.assertEqual(result["change_class"], "normal_change")
                self.assertFalse(result["auto_publish"])
        for register in ({}, {"metrics": cleared["metrics"]}, dict(cleared, refreshable_metrics=[])):
            self.assertFalse(gates.classify_change(candidate, register)["auto_publish"])

    def test_duplicate_metric_id_fails(self):
        self.edit_csv("metrics.csv", lambda rows: rows.append(dict(rows[0])))
        self.blocked("duplicate metric_id")

    def test_unknown_csv_columns_fail(self):
        for path in sorted((self.repo / "data").glob("*.csv")):
            original = path.read_bytes()
            with self.subTest(file=path.name):
                self.edit_csv(path.name, lambda rows: rows[0].update(unexpected="x"))
                try:
                    self.blocked()
                finally:
                    path.write_bytes(original)
        path = self.repo / "data" / "metrics.csv"
        self.edit_csv("metrics.csv", lambda rows: [r.update(unexpected="x") for r in rows])
        with path.open(newline="", encoding="utf-8") as f:
            self.assertIn("unexpected", next(csv.reader(f)))
        self.blocked("unknown, missing or reordered columns")

    def test_unsupported_prose_number_fails(self):
        with self.injected_page("An additional R987654.321 billion was collected."):
            self.blocked("987654.321")

    def test_supplementary_data_requires_sources_and_numbers(self):
        for name, column in (
            ("pit_bands.csv", "individuals_count"),
            ("ombud_stats.csv", "contacts"),
            ("nugent_tracker.csv", "rec_number"),
        ):
            path = self.repo / "data" / name
            original = path.read_bytes()
            for changes, message in (
                ({"source_id": "missing"}, "supplementary figure lacks"),
                ({column: "unknown"}, "invalid numeric value"),
            ):
                with self.subTest(file=name, changes=changes):
                    try:
                        self.edit_csv(name, lambda rows: rows[0].update(changes))
                        self.blocked(message)
                    finally:
                        path.write_bytes(original)

    def test_build_passes_displayed_figures(self):
        with mock.patch.object(builder, "gate5_no_invented_numbers", wraps=gates.gate5_no_invented_numbers) as gate:
            builder.build_site(self.repo, self.out, dev=True)
        displayed = [item for call in gate.call_args_list for item in call.kwargs.get("displayed_figures", ())]
        datasets = {item.get("dataset") for item in displayed}
        self.assertTrue({"pit_bands.csv", "ombud_stats.csv", "nugent_tracker.csv"} <= datasets)
        self.assertTrue(any(item.get("kind") == "rendered_number" for item in displayed))

    def test_invalid_source_urls_fail(self):
        for url in ("https://", "https:///path", "http://www.sars.gov.sa/", "https://www.sars .gov.za/"):
            with self.subTest(url=url):
                self.assertTrue(gates.gate6_sources_and_paused_outlets([url]))

    def test_paused_outlets_fail_in_all_source_fields(self):
        url = "https://www.news24.com/example"
        self.assertTrue(gates.gate6_sources_and_paused_outlets([url]))
        self.edit_csv("sars_releases.csv", lambda rows: rows[-1].update(url=url))
        self.blocked("Gate 6")

    def test_empty_host_in_manifest_fails_build(self):
        self.edit_manifest(lambda rows: rows[0].update(url="https://"))
        self.blocked("Gate 6")

    def test_slug_and_initials_detect_private_names(self):
        names = ["Thandi Mokoena"]
        for text in (
            "https://example.org/news/thandi-mokoena-court",
            "https://example.org/news/thandi_mokoena",
            "https://example.org/news/thandi%2Dmokoena",
            "https://example.org/news/t-mokoena",
            "T. Mokoena appeared in court.",
        ):
            with self.subTest(text=text):
                self.assertTrue(gates.gate1_privacy(text, private_names=names), text)
        self.assertTrue(gates.gate1_privacy("A. Ndlovu appeared in court."))
        self.assertEqual(gates.gate1_privacy("Posts on X. Each post has a source."), [])

    def test_build_loads_private_names(self):
        path = self.private_file(names=["Thandi Mokoena"])
        with self.injected_page('<a href="https://example.org/thandi-mokoena">Source</a>'):
            self.blocked("Gate 1", private_lists=path)
        self.edit_csv("sars_releases.csv", lambda rows: rows[-1].update(title="Thandi Mokoena"))
        self.blocked("Gate 1", private_lists=path)
        inside = self.repo / "private-filter.json"
        shutil.copyfile(path, inside)
        self.blocked("outside the repository", private_lists=inside)

    def test_identity_number_check(self):
        value = "800101" + "5009087"
        self.assertIn("Gate 1: South African identity number pattern detected", gates.gate1_privacy(value))
        self.assertEqual(gates.gate1_privacy("Aggregate count: 800"), [])

    def test_email_check(self):
        value = "person" + "@" + "example.org"
        self.assertIn("Gate 1: unallowlisted email address detected", gates.gate1_privacy(value))
        self.assertEqual(gates.gate1_privacy("privacy@grokforum.site"), [])

    def test_allowed_legal_labels(self):
        self.assertEqual(gates.gate3_neutrality_and_labels("Record", legal_labels=["Convicted"]), [])
        errors = gates.gate3_neutrality_and_labels("Record", legal_labels=["Definitely guilty"])
        self.assertTrue(any("unrecognised legal status label" in e for e in errors))

    def test_stale_x_post(self):
        self.assertEqual(self.check_post(self.post()), [])
        stale = self.post(last_checked_at="2026-12-01T12:00:00+00:00")
        self.assertTrue(any("older than 7 days" in e for e in self.check_post(stale)))

    def test_x_post_missing_check_time(self):
        row = self.post()
        del row["last_checked_at"]
        self.assertTrue(any("has not been availability-checked" in e for e in self.check_post(row)))

    def test_source_hash_length(self):
        manifest = {"s1": {"sha256": "a" * 64, "url": "https://www.sars.gov.za/"}}
        self.assertEqual(gates.gate5_no_invented_numbers([self.metric()], manifest), [])
        manifest["s1"]["sha256"] = "a" * 63
        errors = gates.gate5_no_invented_numbers([self.metric()], manifest)
        self.assertTrue(any("pinned 64-hex" in e for e in errors))

    def test_https_required(self):
        self.assertEqual(gates.gate6_sources_and_paused_outlets(["https://www.sars.gov.za/"]), [])
        errors = gates.gate6_sources_and_paused_outlets(["http://www.sars.gov.za/"])
        self.assertTrue(any("invalid or missing https" in e for e in errors))

    def test_secret_pattern(self):
        secret = "ghp_" + "A" * 36
        self.assertEqual(gates.gate7_public_and_secrets("Public aggregate statistics."), [])
        self.assertIn("Gate 7: secret or private key pattern detected", gates.gate7_public_and_secrets(secret))

    def test_page_errors_stop_build(self):
        # Restrict the injected failure to rendered pages; later gates remain clean.
        def fail(text, **kwargs):
            return ["synthetic rendered-page failure"] if "<!doctype html>" in text else []
        with mock.patch.object(builder, "gate3_neutrality_and_labels", side_effect=fail):
            self.blocked("failed output gates:.*synthetic rendered-page failure")

    def test_shared_privacy_hash(self):
        path = self.repo / "templates" / "watch-privacy-shared-pre-go.html"
        path.write_bytes(path.read_bytes() + b" ")
        self.blocked("Shared privacy block SHA-256")

    def test_pit_percentage_denominator(self):
        builder.build_site(self.repo, self.out, dev=True)
        metrics = {r["metric_id"]: r for r in gates.load_csv(self.repo / "data" / "metrics.csv")}
        phrase = "7.7% of the 8 337 861 registered individuals above the tax threshold"
        self.assertIn(phrase, metrics["tb_pit_above_1m"]["notes"])
        text = (self.out / "tax-base" / "index.html").read_text(encoding="utf-8")
        self.assertIn(phrase, text)
        self.assertNotIn("of assessed taxpayers", text)
