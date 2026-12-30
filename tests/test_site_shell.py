
import csv
import json
import shutil
import tempfile
import unittest
from output_support import PREVIOUS_BUILD, make_previous, target
from html.parser import HTMLParser
from pathlib import Path
from unittest import mock

from sarswatch import build_site as builder

ROOT = Path(__file__).resolve().parents[1]

def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}

class Anchors(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
    def handle_starttag(self, tag, attrs):
        if tag in ("a", "link", "img"):
            self.links.append((tag, dict(attrs)))

SISTERS = {
    "https://publicfunds.grokforum.site/",
    "https://publicfunds.grokforum.site/#/tools",
    "https://tenderwatch.grokforum.site/",
    "https://entitywatch.grokforum.site/",
    "https://zondowatch.grokforum.site/",
    "https://lawwatch.grokforum.site/",
    "https://politicianwatch.grokforum.site/",
    "https://crimewatch.grokforum.site/",
    "https://mediawatch.grokforum.site/",
}

class SiteShellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = target(cls.tmp.name)
        builder.build_site(ROOT, cls.out, site_repo=cls.out.parent, dev=True)
        cls.pages = {p.relative_to(cls.out).as_posix(): p.read_text(encoding="utf-8") for p in cls.out.rglob("*.html")}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def copy_repo(self, tmp):
        dest = Path(tmp) / "repo"
        dest.mkdir()
        for name in ("data", "templates", "source-extracts", "src", "tests", "changes", ".github"):
            shutil.copytree(ROOT / name, dest / name)
        for name in ("LICENSE", "LICENSE-DATA", "COMMERCIAL.md", "README.md", "STATUS.md"):
            shutil.copyfile(ROOT / name, dest / name)
        return dest

    def test_not_found_page(self):
        self.assertIn("404.html", self.pages)
        self.assertFalse((self.out / "404").exists())
        text = self.pages["404.html"]
        head, body = text.split("</head>", 1)
        self.assertIn('<meta name="robots" content="noindex, nofollow">', head)
        self.assertIn("<h1>Page not found</h1>", body)
        self.assertEqual(text.count("https://grokforum.goatcounter.com/count?"), 1)
        self.assertIn('https://grokforum.goatcounter.com/count?p=/sarswatch/404/', text)
        sitemap = self.out / "sitemap.xml"
        if sitemap.exists():
            self.assertNotIn("404", sitemap.read_text())

    def test_shared_shell_links_and_update_time(self):
        sources = json.loads((ROOT / "data" / "sources_manifest.json").read_text())["sources"]
        import datetime
        latest = max(datetime.datetime.fromisoformat(s["fetched_at_sast"]) for s in sources)
        latest = latest.astimezone(datetime.timezone(datetime.timedelta(hours=2)))
        home = self.pages["index.html"]
        def normalise_header(text):
            h = text[text.index("<header>"):text.index("</header>") + 9]
            return h.replace(' aria-current="page"', "")
        footer = home[home.index("<footer>"):home.index("<img src=", home.index("<footer>"))]
        for rel, text in self.pages.items():
            with self.subTest(page=rel):
                path = "/404/" if rel == "404.html" else "/" if rel == "index.html" else "/" + rel.removesuffix("index.html")
                self.assertEqual(builder.check_shell(text, path, latest.isoformat()), [])
                self.assertEqual(normalise_header(text), normalise_header(home))
                self.assertEqual(text[text.index("<footer>"):text.index("<img src=", text.index("<footer>"))], footer)
                positions = [text.index(s) for s in ('<a class="skip"', '<div class="draft"', '<header>', '<main id="main">', '<footer>')]
                self.assertEqual(positions, sorted(positions))
                nav_html = text[text.index('<nav aria-label="Site">'):text.index("</nav>")]
                nav = [nav_html.index('<a href="' + h + '"') for h in ("/", "/method/", "/privacy/", "/tax-base/")]
                self.assertEqual(nav, sorted(nav))
                self.assertEqual(text.count("Sources last retrieved:"), 1)
                self.assertNotIn("/counter/", text)
                self.assertNotIn("<script", text.lower())
                parser = Anchors()
                parser.feed(text)
                for tag, attrs in parser.links:
                    href = attrs.get("href", attrs.get("src", ""))
                    if href.startswith("/") and not href.startswith("//"):
                        target = href.split("#", 1)[0].lstrip("/")
                        if not target or target.endswith("/"):
                            target += "index.html"
                        self.assertTrue((self.out / target).is_file(), (rel, href))
                    if attrs.get("target") == "_blank":
                        rels = set((attrs.get("rel") or "").split())
                        self.assertTrue({"noopener", "noreferrer"} <= rels, (rel, href))

    def test_missing_shell_elements_fail_closed(self):
        text = self.pages["index.html"]
        removals = [
            '<meta name="robots" content="noindex, nofollow">',
            '<div class="draft" role="note"',
            '<a class="skip" href="#main">Skip to content</a>',
            "Part of the Watch network",
            "<p>Software: AGPL-3.0. Data and text: CC BY-SA 4.0.</p>",
            "Our methodology is published on the",
            "Sources last retrieved:",
            'https://grokforum.goatcounter.com/count?p=/sarswatch/"',
        ]
        original = builder.render_page
        for missing in removals:
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as tmp:
                out = target(tmp)
                make_previous(out)
                def altered(**kwargs):
                    rendered = original(**kwargs)
                    return rendered.replace(missing, "")
                with mock.patch.object(builder, "render_page", side_effect=altered):
                    with self.assertRaisesRegex(ValueError, "Shell:"):
                        builder.build_site(ROOT, out, site_repo=out.parent, dev=True)
                self.assertEqual(snapshot(out), PREVIOUS_BUILD)

    def test_sister_links(self):
        found = set()
        for rel, text in self.pages.items():
            parser = Anchors()
            parser.feed(text)
            for tag, attrs in parser.links:
                href = attrs.get("href", "")
                if tag == "a" and ".grokforum.site" in href and "grokforum.goatcounter.com" not in href:
                    if href == "https://watch.grokforum.site/":
                        continue
                    self.assertIn(href, SISTERS, rel)
                    self.assertEqual(attrs.get("rel"), "noopener noreferrer")
                    self.assertIsNone(attrs.get("target"))
                    found.add(href)
        self.assertEqual(found, SISTERS)

    def test_deterministic_build_preserves_repository(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = self.copy_repo(tmp)
            before = snapshot(repo)
            out = target(tmp)
            builder.build_site(repo, out, dev=True)
            self.assertEqual(snapshot(out), snapshot(self.out))
            builder.build_site(repo, out, dev=True)
            self.assertEqual(snapshot(out), snapshot(self.out))
            self.assertEqual(snapshot(repo), before)
            for name in ("LICENSE", "LICENSE-DATA", "COMMERCIAL.md", "README.md", "changes", ".github"):
                self.assertFalse((out / name).exists())
            for unsafe in (repo, repo.parent, repo / "data", repo / "src" / "nested", repo / ".github"):
                with self.assertRaisesRegex(ValueError, "Output directory"):
                    builder.build_site(repo, unsafe, dev=True)
            self.assertEqual(snapshot(repo), before)

    def test_licences_and_account_wording(self):
        import csv
        import re
        for name in ("LICENSE", "LICENSE-DATA", "COMMERCIAL.md"):
            self.assertTrue((ROOT / name).is_file(), name)
        commercial = (ROOT / "COMMERCIAL.md").read_text()
        self.assertIn("written agreement", commercial)
        self.assertIn("privacy@grokforum.site", commercial)
        with (ROOT / "data" / "x_allowlist.csv").open(newline="", encoding="utf-8") as f:
            self.assertEqual(next(csv.reader(f)), ["account_handle", "user_id", "display_name", "account_type", "identity_checked_date"])
        pattern = re.compile(r"verified[_ -]+(?:allowlisted|active|official|media|accounts?|date)|allowlisted[_ -]+verified|verified_date", re.I)
        for rel, text in self.pages.items():
            self.assertIsNone(pattern.search(text), rel)
        self.assertIn("Accounts selected for this register", self.pages["headlines/index.html"])

    def test_privacy_disclosure_matches_counter(self):
        privacy = self.pages["privacy/index.html"]
        own = privacy[privacy.index('<section id="about-this-site">'):]
        self.assertIn("Every page on this site includes a single no-JavaScript GoatCounter image pixel", own)

    def test_data_fields_are_checked(self):
        self.assertEqual(builder.check_data_files(ROOT / "data"), [])
        cases = [
            ("sars_releases.csv", "title", "Contact person@example.org"),
            ("sars_releases.csv", "title", "IRP5 attachment"),
            ("metrics.csv", "notes", "Drafting" + " note"),
            ("x_allowlist.csv", "user_id", "not-a-number"),
        ]
        import csv
        for filename, column, value in cases:
            with self.subTest(filename=filename, column=column), tempfile.TemporaryDirectory() as tmp:
                repo = self.copy_repo(tmp)
                path = repo / "data" / filename
                with path.open(newline="", encoding="utf-8") as f:
                    rows = list(csv.DictReader(f))
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
                    writer.writeheader()
                    rows[0][column] = value
                    writer.writerows(rows)
                self.assertTrue(builder.check_data_files(repo / "data"))
                out = target(tmp)
                make_previous(out)
                with self.assertRaises(ValueError):
                    builder.build_site(repo, out, dev=True)
                self.assertEqual(snapshot(out), PREVIOUS_BUILD)

    def test_malformed_missing_and_duplicate_data(self):
        for mode in ("short", "long", "empty", "duplicate_header", "missing", "duplicate_source", "bad_time", "unexpected"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as tmp:
                repo = self.copy_repo(tmp)
                path = repo / "data" / "nugent_tracker.csv"
                manifest = repo / "data" / "sources_manifest.json"
                if mode == "short":
                    with path.open("a", encoding="utf-8") as f:
                        f.write("only-one-column" + chr(10))
                elif mode == "long":
                    with path.open("a", encoding="utf-8") as f:
                        f.write(",".join(["x"] * 20) + chr(10))
                elif mode == "empty":
                    path.write_text("")
                elif mode == "duplicate_header":
                    path.write_text("a,a" + chr(10) + "1,2" + chr(10))
                elif mode == "missing":
                    path.unlink()
                elif mode == "unexpected":
                    (repo / "data" / "other.txt").write_text("unexpected")
                else:
                    data = json.loads(manifest.read_text())
                    if mode == "duplicate_source":
                        data["sources"].append(data["sources"][0])
                    else:
                        data["sources"][0]["fetched_at_sast"] = "2026-12-29T15:00:00"
                    manifest.write_text(json.dumps(data))
                out = target(tmp)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    builder.build_site(repo, out, dev=True)
                self.assertFalse(out.exists())

    def test_each_output_gate_blocks_the_build(self):
        # Each gate is connected to the build, and a classifier or gate error fails closed.
        names = [
            "gate1_privacy", "gate2_taa_confidentiality", "gate3_neutrality_and_labels",
            "gate4_quotes_and_x_register", "gate7_public_and_secrets",
            "gate5_no_invented_numbers", "gate6_sources_and_paused_outlets",
        ]
        for name in names:
            with self.subTest(gate=name), tempfile.TemporaryDirectory() as tmp:
                out = target(tmp)
                with mock.patch.object(builder, name, return_value=["synthetic failure"]):
                    with self.assertRaisesRegex(ValueError, "synthetic failure"):
                        builder.build_site(ROOT, out, site_repo=out.parent, dev=True)
                self.assertFalse(out.exists())
                with mock.patch.object(builder, name, side_effect=RuntimeError("synthetic error")):
                    with self.assertRaises(RuntimeError):
                        builder.build_site(ROOT, out, site_repo=out.parent, dev=True)
                self.assertFalse(out.exists())
