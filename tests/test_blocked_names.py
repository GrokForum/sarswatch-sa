import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from sarswatch import build_site as builder
from output_support import target

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/blocked-names.json"


class BlockedNamesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.repo = self.base / "repo"
        self.repo.mkdir()
        for name in ("data", "templates", "source-extracts"):
            shutil.copytree(ROOT / name, self.repo / name)
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        self.git("add", "-A")
        self.blocked = self.base / "blocked.txt"
        names = [part[::-1] for part in json.loads(FIXTURE.read_text(encoding="utf-8"))]
        self.blocked.write_text(chr(10).join(names) + chr(10), encoding="utf-8")
        self.name = names[0]
        self.out = target(self.base)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def run_check(self, path=None, *extra):
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1")
        env.pop("SARSWATCH_BLOCKED_NAMES", None)
        command = [sys.executable, "-m", "sarswatch.names_check", "--repo", str(self.repo)]
        if path is not None:
            command += ["--blocked-names", str(path)]
        return subprocess.run(command + list(extra), cwd=ROOT, env=env, capture_output=True, text=True)

    def test_clean_repository_passes(self):
        result = self.run_check(self.blocked)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Blocked-names check passed", result.stdout)

    def test_current_repository_passes_with_fixture(self):
        from sarswatch.names_check import load_blocked_names, scan_repository
        terms = load_blocked_names(self.blocked, [ROOT])
        count, errors = scan_repository(ROOT, terms)
        self.assertGreater(count, 0)
        self.assertEqual(errors, [])

    def test_missing_empty_and_internal_lists_fail(self):
        empty = self.base / "empty.txt"
        empty.write_text("# no entries" + chr(10), encoding="utf-8")
        inside = self.repo / "inside.txt"
        shutil.copyfile(self.blocked, inside)
        for path in (None, self.base / "missing.txt", empty, inside):
            with self.subTest(path=path):
                result = self.run_check(path)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(self.name, result.stdout + result.stderr)

    def test_blocked_name_in_data_extract_and_site_fails(self):
        variants = [
            self.name.lower(),
            self.name.replace(" ", "-"),
            self.name.replace(" ", "%20"),
            self.name.replace(" ", "<b> </b>"),
            "&#" + str(ord(self.name[0])) + ";" + self.name[1:],
        ]
        path = self.repo / "data/extract.txt"
        for index, variant in enumerate(variants):
            with self.subTest(index=index):
                path.write_text("Record: " + variant, encoding="utf-8")
                self.git("add", "data/extract.txt")
                result = self.run_check(self.blocked)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("blocked name #1", result.stderr)
                self.assertNotIn(self.name.lower(), (result.stdout + result.stderr).lower())
        # A staged match still fails if the working copy has been cleaned.
        path.write_text("clean", encoding="utf-8")
        self.assertNotEqual(self.run_check(self.blocked).returncode, 0)
        self.git("rm", "-q", "-f", "data/extract.txt")
        self.out.mkdir(parents=True)
        (self.out / "index.html").write_text("<p>" + self.name + "</p>", encoding="utf-8")
        result = self.run_check(self.blocked, "--site-dir", str(self.out))
        self.assertNotEqual(result.returncode, 0)

    def test_checker_receives_names_and_must_run_check(self):
        kit = self.base / "kit.py"
        lines = [
            "import sys",
            "args = sys.argv",
            "ok = '--names-file' in args and args[args.index('--names-file') + 1] == "
            + repr(str(self.blocked.resolve())),
            "print('[PASS] names (0 finding(s))' if ok else '[SKIP] names (0 finding(s))')",
        ]
        kit.write_text(chr(10).join(lines), encoding="utf-8")
        result = self.run_check(self.blocked, "--checker", str(kit))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        kit.write_text("print('[SKIP] names (0 finding(s))')", encoding="utf-8")
        result = self.run_check(self.blocked, "--checker", str(kit))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not pass", result.stderr)

    def test_build_applies_blocked_names(self):
        original = builder.render_page

        def render(**kwargs):
            return original(**kwargs).replace("</main>", "<p>" + self.name + "</p></main>")

        with mock.patch.object(builder, "render_page", side_effect=render):
            with self.assertRaisesRegex(ValueError, "Gate 1"):
                builder.build_site(self.repo, self.out, site_repo=self.out.parent, blocked_names=self.blocked)
        self.assertFalse(self.out.exists())
        with self.assertRaisesRegex(ValueError, "blocked-names file"):
            builder.build_site(self.repo, self.out, site_repo=self.out.parent, blocked_names=self.base / "missing.txt")
        builder.build_site(self.repo, self.out, site_repo=self.out.parent, blocked_names=self.blocked)
        self.assertTrue((self.out / "index.html").is_file())

        releases = self.repo / "data/sars_releases.csv"
        with releases.open(newline="", encoding="utf-8") as f:
            rows = list(csv.reader(f))
        rows[-1][0] = self.name
        with releases.open("w", newline="", encoding="utf-8") as f:
            csv.writer(f).writerows(rows)
        with self.assertRaisesRegex(ValueError, "Gate 1: blocked name detected"):
            builder.build_site(self.repo, self.out, site_repo=self.out.parent, blocked_names=self.blocked)
