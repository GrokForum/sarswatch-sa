import copy
import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sarswatch import build_site as builder
from sarswatch import gates
from sarswatch.source_evidence import (
    EVIDENCE_FILE, FIELDS, digest, load_evidence, verify_snapshots,
)
import shutil

ROOT = Path(__file__).resolve().parents[1]


class SourceEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        for name in ("data", "templates", "source-extracts"):
            shutil.copytree(ROOT / name, self.repo / name)
        self.out = self.repo / "build-out"
        self.manifest = gates.load_manifest(self.repo / "data/sources_manifest.json")
        self.evidence = load_evidence(self.repo)
        self.data = {name: gates.load_csv(self.repo / "data" / name) for name in FIELDS}

    def check(self):
        return gates.gate5_no_invented_numbers(
            self.data["metrics.csv"], self.manifest,
            source_evidence=self.evidence, evidence_datasets=self.data,
        )

    def write_csv(self, name):
        rows = self.data[name]
        with (self.repo / "data" / name).open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    def write_evidence(self):
        (self.repo / EVIDENCE_FILE).write_text(json.dumps(self.evidence, ensure_ascii=False), encoding="utf-8")

    def test_all_recorded_figures_match_extracts(self):
        self.assertEqual(self.check(), [])

    def test_every_changed_figure_is_rejected(self):
        for name, fields in FIELDS.items():
            for row in self.data[name]:
                for field in fields:
                    original = row[field]
                    with self.subTest(dataset=name, field=field, original=original):
                        row[field] = "987654.321"
                        try:
                            self.assertTrue(self.check())
                        finally:
                            row[field] = original

    def test_fabricated_value_with_valid_source_blocks_build(self):
        metric = next(row for row in self.data["metrics.csv"] if row["metric_id"] == "tb_net_revenue")
        self.assertIn(metric["source_id"], self.manifest)
        metric["value"] = "R2 999.9 billion"
        self.write_csv("metrics.csv")
        with self.assertRaisesRegex(ValueError, "tb_net_revenue.*recorded value does not match the source extract"):
            builder.build_site(self.repo, self.out, dev=True)
        self.assertFalse(self.out.exists())

    def test_supplementary_fabricated_values_block_build(self):
        for name, field in (("pit_bands.csv", "individuals_count"), ("ombud_stats.csv", "contacts")):
            with self.subTest(dataset=name):
                original = self.data[name][0][field]
                self.data[name][0][field] = "987654"
                self.write_csv(name)
                try:
                    with self.assertRaisesRegex(ValueError, "recorded value does not match the source extract"):
                        builder.build_site(self.repo, self.out, dev=True)
                finally:
                    self.data[name][0][field] = original
                    self.write_csv(name)

    def test_missing_evidence_blocks_build(self):
        path = self.repo / EVIDENCE_FILE
        path.unlink()
        with self.assertRaisesRegex(ValueError, "source extracts are missing or unreadable"):
            builder.build_site(self.repo, self.out, dev=True)

    def test_missing_record_is_rejected(self):
        del self.evidence["records"]["metrics.csv|tb_net_revenue|value"]
        self.assertTrue(any("no source evidence" in error for error in self.check()))

    def test_changed_extract_and_source_pin_are_rejected(self):
        original = copy.deepcopy(self.evidence)
        self.evidence["extracts"]["net_revenue"]["text"] += " changed"
        self.assertTrue(any("has changed" in error for error in self.check()))
        self.evidence = copy.deepcopy(original)
        self.evidence["extracts"]["net_revenue"]["source_sha256"] = "0" * 64
        self.assertTrue(any("does not match its pinned source" in error for error in self.check()))

    def test_evidence_from_another_source_is_rejected(self):
        metric = next(row for row in self.data["metrics.csv"] if row["metric_id"] == "tb_net_revenue")
        metric["source_id"] = "treasury_budget_2026_ch4"
        self.assertTrue(any("different source" in error for error in self.check()))

    def test_capture_cannot_take_part_of_a_number(self):
        record = self.evidence["records"]["metrics.csv|tb_net_revenue|value"]
        spec = next(iter(record["values"].values()))
        spec["from"]["match"] = "net revenue of R[[v]].3 billion"
        errors = self.check()
        self.assertTrue(any("capture splits a number" in error for error in errors), errors)

    def test_changed_displayed_values_block_build(self):
        original = builder.render_metrics_table

        def changed(*args, **kwargs):
            return original(*args, **kwargs).replace(
                "<td>R2 010.3 billion</td>", "<td>R2 010.4 billion</td>"
            )

        with mock.patch.object(builder, "render_metrics_table", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "displayed value for tb_net_revenue"):
                builder.build_site(self.repo, self.out, dev=True)
        self.assertFalse(self.out.exists())

    def test_changed_home_card_is_rejected(self):
        original = builder.render_page

        def changed(**kwargs):
            return original(**kwargs).replace(
                '<p class="val">R2 010.3 billion</p>', '<p class="val">R2 010.4 billion</p>'
            )

        with mock.patch.object(builder, "render_page", side_effect=changed):
            with self.assertRaisesRegex(ValueError, "home card"):
                builder.build_site(self.repo, self.out, dev=True)

    def test_changed_release_title_is_rejected(self):
        path = self.repo / "data/sars_releases.csv"
        rows = gates.load_csv(path)
        rows[0]["title"] = "A different release title"
        with path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
        with self.assertRaisesRegex(ValueError, "media releases do not match"):
            builder.build_site(self.repo, self.out, dev=True)

    def test_private_name_in_extract_blocks_build(self):
        private = self.base / "filtering.json"
        name = "Example Person"
        private.write_text(json.dumps({"private_names": [name], "internal_terms": ["Synthetic Restricted Phrase Alpha"]}), encoding="utf-8")
        extract = self.evidence["extracts"]["net_revenue"]
        extract["text"] += " " + name
        extract["sha256"] = digest(extract["text"])
        self.write_evidence()
        with self.assertRaisesRegex(ValueError, "Source extract net_revenue"):
            builder.build_site(self.repo, self.out, private_lists=private)

    def test_snapshots_are_verified_offline(self):
        folder = self.base / "snapshots"
        folder.mkdir()
        content = b"<html><body><p>Example revenue was R12 billion.</p></body></html>"
        snapshot = folder / "example.html"
        snapshot.write_bytes(content)
        sha = hashlib.sha256(content).hexdigest()
        manifest = {"sources": [{"id": "example", "sha256": sha, "bytes": len(content)}]}
        (self.repo / "data/sources_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        text = "Example revenue was R12 billion."
        self.evidence = {
            "extracts": {
                "example": {
                    "source_id": "example", "source_sha256": sha, "page": None,
                    "location": "Web page", "text": text, "sha256": digest(text),
                }
            },
            "records": {},
        }
        self.write_evidence()
        self.assertEqual(verify_snapshots(self.repo, folder), [])

        extract = self.evidence["extracts"]["example"]
        extract["text"] = "Example revenue was R13 billion."
        extract["sha256"] = digest(extract["text"])
        self.write_evidence()
        self.assertTrue(any("text not found" in error for error in verify_snapshots(self.repo, folder)))

        extract["text"] = text
        extract["sha256"] = digest(text)
        self.write_evidence()
        snapshot.write_bytes(content.replace(b"R12", b"R13"))
        self.assertTrue(any("pinned hash" in error for error in verify_snapshots(self.repo, folder)))
