import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sarswatch import build_site as builder
from output_support import PREVIOUS_BUILD, make_previous

ROOT = Path(__file__).resolve().parents[1]


def contents(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes()
            for p in sorted(folder.rglob("*")) if p.is_file() and not p.is_symlink()}


class OutputDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.site = self.base / "separate-site"
        self.out = self.site / "public"

    def test_refuses_directories_outside_designated_targets(self):
        for existing in ("unrelated", "previous", "empty", "new"):
            with self.subTest(existing=existing):
                out = self.base / existing
                if existing == "unrelated":
                    out.mkdir()
                    (out / "notes.txt").write_text("keep", encoding="utf-8")
                elif existing == "previous":
                    make_previous(out)
                elif existing == "empty":
                    out.mkdir()
                before = contents(out) if out.exists() else None
                with self.assertRaisesRegex(ValueError, "Output directory"):
                    builder.build_site(ROOT, out)
                self.assertEqual(contents(out) if out.exists() else None, before)

    def test_refuses_other_files_in_designated_target(self):
        for extra in ("notes.txt", "assets/other.css", "CNAME", "changes/record.md"):
            with self.subTest(extra=extra):
                site = self.base / extra.replace("/", "-")
                out = site / "public"
                make_previous(out)
                path = out / extra
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("keep", encoding="utf-8")
                before = contents(out)
                with self.assertRaisesRegex(ValueError, "contains other files"):
                    builder.build_site(ROOT, out, site_repo=site)
                self.assertEqual(contents(out), before)

    def test_refuses_unrecognised_target_and_symlinks(self):
        self.out.mkdir(parents=True)
        (self.out / "index.html").write_text("another website", encoding="utf-8")
        (self.out / "robots.txt").write_bytes(PREVIOUS_BUILD["robots.txt"])
        before = contents(self.out)
        with self.assertRaisesRegex(ValueError, "not a previous"):
            builder.build_site(ROOT, self.out, site_repo=self.site)
        self.assertEqual(contents(self.out), before)

        make_previous(self.out)
        external = self.base / "external.txt"
        external.write_text("keep", encoding="utf-8")
        (self.out / "404.html").symlink_to(external)
        with self.assertRaisesRegex(ValueError, "symbolic link"):
            builder.build_site(ROOT, self.out, site_repo=self.site)
        self.assertEqual(external.read_text(encoding="utf-8"), "keep")

    def test_refuses_site_repository_root(self):
        make_previous(self.out)
        (self.site / "README.md").write_text("keep", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Output directory"):
            builder.build_site(ROOT, self.site, site_repo=self.site)
        self.assertEqual((self.site / "README.md").read_text(encoding="utf-8"), "keep")

    def test_rebuilds_designated_previous_build(self):
        make_previous(self.out)
        builder.build_site(ROOT, self.out, site_repo=self.site)
        self.assertTrue((self.out / "404.html").is_file())
        builder.build_site(ROOT, self.out, site_repo=self.site)

    def test_file_added_during_build_is_preserved(self):
        make_previous(self.out)
        original = builder.check_output_directory
        calls = []

        def check(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                (self.out / "late.txt").write_text("keep", encoding="utf-8")
            return original(*args, **kwargs)

        with mock.patch.object(builder, "check_output_directory", side_effect=check):
            with self.assertRaisesRegex(ValueError, "contains other files"):
                builder.build_site(ROOT, self.out, site_repo=self.site)
        expected = dict(PREVIOUS_BUILD, **{"late.txt": b"keep"})
        self.assertEqual(contents(self.out), expected)
