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
from sarswatch import gates
from output_support import PREVIOUS_BUILD, make_previous, target

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests/fixtures/filtering.json"


class PrivateFilteringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.out = target(self.base)
        make_previous(self.out)
        self.lists = self.base / "filtering.json"
        shutil.copyfile(FIXTURE, self.lists)
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def assert_preserved(self):
        self.assertEqual(
            {p.name: p.read_bytes() for p in self.out.iterdir()},
            PREVIOUS_BUILD,
        )

    def environment(self, value=None):
        patcher = mock.patch.dict(os.environ, {}, clear=False)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop("SARSWATCH_PRIVATE_LISTS", None)
        if value is not None:
            os.environ["SARSWATCH_PRIVATE_LISTS"] = value

    def test_default_build_requires_private_lists(self):
        self.environment()
        with self.assertRaisesRegex(ValueError, "Private filtering lists are required"):
            builder.build_site(ROOT, self.out, site_repo=self.out.parent)
        self.assert_preserved()
        with self.assertRaises(FileNotFoundError):
            builder.build_site(ROOT, self.out, private_lists=self.base / "missing.json", site_repo=self.out.parent)
        self.assert_preserved()
        with mock.patch.dict(os.environ, {"SARSWATCH_PRIVATE_LISTS": ""}):
            with self.assertRaisesRegex(ValueError, "Private filtering lists"):
                builder.build_site(ROOT, self.out, site_repo=self.out.parent)
        self.assert_preserved()

    def test_empty_private_lists_fail(self):
        self.environment()
        cases = [
            "",
            "  \n",
            "{}",
            json.dumps({"internal_terms": [], "private_names": self.data["private_names"]}),
            json.dumps({"internal_terms": self.data["internal_terms"], "private_names": []}),
            json.dumps({"internal_terms": [], "private_names": []}),
            json.dumps({"internal_terms": [" "], "private_names": self.data["private_names"]}),
            json.dumps({"internal_terms": ["<b></b>"], "private_names": self.data["private_names"]}),
        ]
        for content in cases:
            with self.subTest(content=content):
                self.lists.write_text(content, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "Private filtering lists"):
                    builder.build_site(ROOT, self.out, private_lists=self.lists, site_repo=self.out.parent)
                self.assert_preserved()

    def test_default_build_applies_fixture_lists(self):
        self.environment(str(self.lists))
        for key, gate in (("internal_terms", "Gate 7"), ("private_names", "Gate 1")):
            with self.subTest(key=key):
                original = builder.render_page

                def render(**kwargs):
                    return original(**kwargs).replace(
                        "</main>", "<p>" + self.data[key][0].lower() + "</p></main>")

                with mock.patch.object(builder, "render_page", side_effect=render):
                    with self.assertRaisesRegex(ValueError, gate):
                        builder.build_site(ROOT, self.out, site_repo=self.out.parent)
                self.assert_preserved()
        builder.build_site(ROOT, self.out, site_repo=self.out.parent)
        self.assertTrue((self.out / "index.html").is_file())

    def test_command_line_default_and_development_mode(self):
        self.environment()
        env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), PYTHONDONTWRITEBYTECODE="1")
        command = [sys.executable, "-m", "sarswatch.build_site", "--repo", str(ROOT), "--out", str(self.out), "--site-repo", str(self.out.parent)]
        result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Private filtering lists are required", result.stderr)
        self.assert_preserved()
        result = subprocess.run(command + ["--private-lists", str(self.lists)],
                                cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        first = {p.relative_to(self.out): p.read_bytes() for p in self.out.rglob("*") if p.is_file()}
        result = subprocess.run(command + ["--dev"], cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        second = {p.relative_to(self.out): p.read_bytes() for p in self.out.rglob("*") if p.is_file()}
        self.assertEqual(first, second)

    def test_default_internal_wording_without_private_lists(self):
        self.environment()
        words = [
            ("site", "bot"), ("revi" + "ewer", "a"), ("revi" + "ewer", "b"), ("review", "bot"),
            ("assis" + "tant", "bot"), ("orchestr" + "ator", "bot"), ("int" + "ernal", "review"),
            ("internal", "note"), ("review", "comment"), ("agent", "instruction"),
            ("owner", "override"), ("approval", "pending"), ("pending", "approval"),
        ]
        for pair in words:
            text = " ".join(pair)
            with self.subTest(text=text):
                self.assertTrue(gates.gate7_public_and_secrets(text))
                self.assertTrue(gates.gate7_public_and_secrets(text.upper()))
        for text in ("Go to the Home page.", "SARS published its annual report.",
                     "The court reviewed the matter.", "Public aggregate statistics."):
            self.assertEqual(gates.gate7_public_and_secrets(text), [])
        repo = self.base / "repo"
        repo.mkdir()
        for name in ("data", "templates"):
            shutil.copytree(ROOT / name, repo / name)
        path = repo / "data/metrics.csv"
        text = path.read_text(encoding="utf-8")
        self.assertIn("Personal Income Tax share of tax revenue", text)
        phrase = " ".join(("Internal", "note")) + ": " + " ".join(("pending", "approval"))
        path.write_text(text.replace("Personal Income Tax share of tax revenue", phrase), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Gate 7"):
            builder.build_site(repo, self.out, dev=True, site_repo=self.out.parent)
        self.assert_preserved()

    def test_workflow_uses_fixture_in_default_mode(self):
        workflow = (ROOT / ".github/workflows/pr-check.yml").read_text(encoding="utf-8")
        self.assertIn("tests/fixtures/filtering.json", workflow)
        self.assertIn("SARSWATCH_PRIVATE_LISTS", workflow)
        builds = [line for line in workflow.splitlines() if "python3 -m sarswatch.build_site" in line]
        self.assertTrue(builds)
        for line in builds:
            self.assertNotIn("--dev", line)
