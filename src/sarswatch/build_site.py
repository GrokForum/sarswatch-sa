"""Static HTML site generator for SARS Watch SA."""

from __future__ import annotations

import argparse
import collections
import csv
import datetime
import json
import os
import tempfile
import re
import hashlib
import html
import shutil
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from sarswatch import names_check
from sarswatch.source_evidence import load_evidence, normalise as normalise_extract
from sarswatch.gates import (
    GENERIC_INTERNAL_TERMS,
    load_private_lists,
    numeric_tokens,
    supplementary_figures,
    gate1_privacy,
    gate2_taa_confidentiality,
    gate3_neutrality_and_labels,
    gate4_quotes_and_x_register,
    gate5_no_invented_numbers,
    gate6_sources_and_paused_outlets,
    gate7_public_and_secrets,
    load_csv,
    load_manifest,
)

SHARED_PRIVACY_SHA256 = "53ed3da8555d18ea0f6153fb1f8546fcf74399561517f2995045c2c502a0896b"
SITE_NAME = "SARS Watch SA"
SITE_SLUG = "sarswatch"

NAV_ITEMS = [
    ("/", "Home"),
    ("/method/", "Method"),
    ("/privacy/", "Privacy"),
    ("/tax-base/", "Tax base"),
    ("/enforcement/", "Enforcement"),
    ("/headlines/", "Headlines"),
    ("/governance/", "Governance"),
    ("/where-it-goes/", "Where it goes"),
    ("/corrections/", "Corrections"),
]

CSS_TEXT = (
    'body{font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;line-height:1.5;margin:0;color:#1b1b1b;background:#fff}\n'
    '.skip{position:absolute;left:-9999px}\n'
    '.skip:focus{left:1rem;top:1rem;background:#fff;padding:.5rem}\n'
    '.draft{background:#fff4d6;border-bottom:2px solid #c98a00;padding:.5rem 1rem}\n'
    'header,main,footer{max-width:68rem;margin:0 auto;padding:0 1rem}\n'
    '.brand{font-weight:700;font-size:1.2rem}\n'
    'nav ul{list-style:none;padding:0;display:flex;gap:1rem;flex-wrap:wrap}\n'
    'nav a[aria-current]{font-weight:700}\n'
    'table{border-collapse:collapse;width:100%;margin:1rem 0}\n'
    'th,td{border:1px solid #ccc;padding:.35rem .5rem;text-align:left;vertical-align:top}\n'
    'th{background:#f3f3f3}\n'
    '.num{text-align:right;white-space:nowrap}\n'
    '.label{display:inline-block;border:1px solid #888;border-radius:3px;padding:0 .35rem;font-size:.85rem}\n'
    '.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(15rem,1fr));gap:1rem;margin:1rem 0}\n'
    '.card{border:1px solid #ddd;padding:.75rem 1rem}\n'
    '.card h2,.card h3{margin-top:0;font-size:1rem}\n'
    '.card .val{font-size:1.25rem;font-weight:700;margin:.25rem 0}\n'
    '.meta{color:#444;font-size:.92rem}\n'
    'blockquote{margin:.5rem 0;padding-left:.75rem;border-left:3px solid #bbb}\n'
    'footer{border-top:1px solid #ccc;margin-top:2rem;padding-top:1rem;font-size:.9rem}\n'
)


def esc(value: str) -> str:
    return html.escape(value or "", quote=True)


def status_badge(status: str) -> str:
    text = (status or "").strip()
    label = {
        "actual": "Actual",
        "estimate": "Estimate",
        "reported status": "Reported status",
        "not published": "Not published",
        "not available": "Not available",
        "no figures yet": "No figures yet",
    }.get(text.lower(), text.title() or "Not published")
    return f'<span class="label">{esc(label)}</span>'


def check_shell(text: str, path: str, updated: str | None = None) -> list[str]:
    """Check the shared header, footer, draft notices and counter on a rendered page."""
    errors = []
    required = [
        '<meta name="robots" content="noindex, nofollow">',
        """<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; img-src 'self' https://grokforum.goatcounter.com; base-uri 'none'; form-action 'none'">""",
        '<a class="skip" href="#main">Skip to content</a>',
        '<div class="draft" role="note"><p><strong>DRAFT.</strong> This site is an unfinished draft and is not published. It is not indexed. Every fact carries a source and a label.</p></div>',
        f'<header><p class="brand"><a href="/">{SITE_NAME}</a></p>',
        '<a href="https://watch.grokforum.site/" rel="noopener noreferrer">Part of the Watch network — watch.grokforum.site</a>',
        "<p>Software: AGPL-3.0. Data and text: CC BY-SA 4.0.</p>",
        '<p><abbr title="Errors and omissions excepted">E&amp;OE</abbr>. Findings are subject to the source data. Our methodology is published on the <a href="/method/">Method</a> page. Report errors to <a href="mailto:privacy@grokforum.site">privacy@grokforum.site</a>; confirmed errors will be retracted.</p>',
    ]
    for item in required:
        if item not in text:
            errors.append(f"Shell: missing {item}")
    head = text.split("</head>", 1)[0]
    if '<meta name="robots" content="noindex, nofollow">' not in head:
        errors.append("Shell: noindex is not in the document head")
    pixel = f'<img src="https://grokforum.goatcounter.com/count?p=/{SITE_SLUG}{path}" alt="" width="1" height="1">'
    if text.count(pixel) != 1 or text.count("https://grokforum.goatcounter.com/count?") != 1:
        errors.append("Shell: expected exactly one counter image for this page")
    if updated is not None and text.count(health_line(updated)) != 1:
        errors.append("Shell: missing data update time")
    return errors


def health_line(updated: str) -> str:
    shown = updated[:10] + " " + updated[11:16]
    return f'<p class="meta">Sources last retrieved: <time datetime="{esc(updated)}">{esc(shown)} SAST</time>.</p>'


def render_page(
    *,
    path: str,
    title: str,
    description: str,
    body_html: str,
    updated: str | None = None,
) -> str:
    nav_links = []
    for href, label in NAV_ITEMS:
        current = ' aria-current="page"' if href == path else ""
        nav_links.append(f'<li><a href="{href}"{current}>{esc(label)}</a></li>')
    pixel = (
        f'<img src="https://grokforum.goatcounter.com/count?p=/{SITE_SLUG}{path}" '
        f'alt="" width="1" height="1">'
    )
    return (
        "<!doctype html>\n"
        '<html lang="en-ZA">\n'
        "<head>\n"
        '<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        '<meta name="robots" content="noindex, nofollow">\n'
        '<meta http-equiv="Content-Security-Policy" '
        "content=\"default-src 'none'; style-src 'self'; img-src 'self' https://grokforum.goatcounter.com; base-uri 'none'; form-action 'none'\">\n"
        '<meta name="referrer" content="no-referrer">\n'
        f'<meta name="description" content="{esc(description)}">\n'
        '<link rel="stylesheet" href="/assets/site.css">\n'
        f"<title>DRAFT · {esc(title)} · {SITE_NAME}</title>\n"
        "</head>\n"
        "<body>\n"
        '<a class="skip" href="#main">Skip to content</a>\n'
        '<div class="draft" role="note"><p><strong>DRAFT.</strong> This site is an unfinished draft and is not published. It is not indexed. Every fact carries a source and a label.</p></div>\n'
        f'<header><p class="brand"><a href="/">{SITE_NAME}</a></p>\n'
        f'<nav aria-label="Site"><ul>{"".join(nav_links)}</ul></nav></header>\n'
        f'<main id="main">\n{body_html}\n{health_line(updated) if updated else ""}\n</main>\n'
        "<footer>\n"
        '<p>Status labels: Actual, Estimate, Reported status, Not published, Commission finding (not a court finding), Tax Ombud systemic recommendation (not legally binding) (<a href="/method/">Method</a>). <a href="/privacy/">Privacy notice</a>.</p>\n'
        '<p><a href="https://watch.grokforum.site/" rel="noopener noreferrer">Part of the Watch network — watch.grokforum.site</a></p>\n'
        "<p>Software: AGPL-3.0. Data and text: CC BY-SA 4.0.</p>\n"
        '<p><abbr title="Errors and omissions excepted">E&amp;OE</abbr>. Findings are subject to the source data. Our methodology is published on the <a href="/method/">Method</a> page. Report errors to <a href="mailto:privacy@grokforum.site">privacy@grokforum.site</a>; confirmed errors will be retracted.</p>\n'
        f"{pixel}\n"
        "</footer>\n"
        "</body>\n"
        "</html>\n"
    )


DISCLAIMER_HTML = '<p>SARS Watch publishes figures released by SARS, National Treasury, Parliament, the Office of the Tax Ombud and the courts, each with its source, period and date checked. Figures are shown side by side for comparison. They measure different things over different periods, and some are estimates. Placing them together does not suggest any finding about SARS or any person. SARS Watch does not accuse SARS or any person of unlawful conduct or improper motive. Headlines from posts on X are quoted as published by their authors and show how issues were reported. They are not findings of fact.</p>\n<p>Individual taxpayers are never named unless convicted by a court or named in a public court judgment that itself names them.</p>\n'

SOURCE_NAMES = {
    "sars_2026_revenue": "SARS revenue media release, 1 April 2026",
    "sars_2026_taxstats_release": "National Treasury and SARS Tax Statistics statement, 18 December 2026",
    "treasury_budget_2026_ch4": "National Treasury Budget Review 2026, Chapter 4",
    "pmg_nw4740": "Minister of Finance reply NW4740, 7 September 2026",
    "pmg_nw1165": "Minister of Finance reply NW1165, 31 March 2026",
    "sars_track_and_trace": "SARS Track and Trace media release, 10 December 2026",
    "sars_annual_reports_index": "SARS annual reports",
    "sars_media_releases": "SARS media releases",
    "presidency_nugent_report": "Nugent Commission Final Report, 11 December 2018",
    "pmg_oto_ar_2025_26": "Office of the Tax Ombud Annual Report 2025/26",
    "oto_systemic_issues": "Office of the Tax Ombud systemic issues",
    "sars_2026_taxstats_main": "National Treasury and SARS, 2026 Tax Statistics, 18 December 2026"
}


def source_link(manifest: dict[str, dict[str, Any]], source_id: str, label: str) -> str:
    return f'<a href="{esc(manifest[source_id]["url"])}" rel="noopener noreferrer">{esc(label)}</a>'


def publication_date(value: str) -> str:
    date = datetime.date.fromisoformat(value)
    months = ("January", "February", "March", "April", "May", "June",
              "July", "August", "September", "October", "November", "December")
    return f"{date.day} {months[date.month - 1]} {date.year}"


def render_metrics_table(
    rows: list[dict[str, str]],
    manifest: dict[str, dict[str, Any]],
    caption: str,
) -> str:
    trs = []
    for r in rows:
        status = r["value_status"].strip().lower()
        val = (r["value"] or "").strip()
        period = (r["period"] or "").strip()
        if not val:
            if status == "not published":
                val = "Not published by SARS/Treasury"
            elif status == "not available":
                val = "Not available when checked"
            elif status == "no figures yet" and r["metric_id"] == "hl_x_headline_register":
                val = "No posts collected"
            else:
                raise ValueError(f"Blank figure without a valid status: {r['metric_id']}")
        if not period:
            period = "Not published" if status == "not published" else "Not available"
        if r["metric_id"] == "hl_x_headline_register" and status == "no figures yet":
            source = f'<td>{esc(r["source_name"])}</td>'
        else:
            links = source_link(manifest, r["source_id"], r["source_name"])
            if r["metric_id"] == "gv_nugent_status":
                links += " and " + source_link(manifest, "presidency_nugent_report", "Nugent Commission Final Report (11 December 2018)")
            elif r["metric_id"] == "gv_oto_systemic":
                links += " and " + source_link(manifest, "pmg_oto_ar_2025_26", "Office of the Tax Ombud Annual Report 2025/26, via PMG")
            source = f'<td>{links} <br><span class="meta">Checked {esc(r["date_checked"])}</span></td>'
        trs.append(
            "<tr>"
            f'<td><strong>{esc(r["metric_name"])}</strong><br><span class="meta">{esc(r["notes"])}</span></td>'
            f"<td>{esc(val)}</td>"
            f"<td>{esc(period)}</td>"
            f"<td>{status_badge(r['value_status'])}</td>"
            + source
            + "</tr>"
        )
    return (
        f"<table><caption>{esc(caption)}</caption>"
        "<thead><tr>"
        '<th scope="col">Indicator</th>'
        '<th scope="col">Published figure</th>'
        '<th scope="col">Period</th>'
        '<th scope="col">Status</th>'
        '<th scope="col">Primary source</th>'
        "</tr></thead>"
        f"<tbody>{''.join(trs)}</tbody></table>"
    )


DATA_FILES = {
    "metrics.csv", "nugent_tracker.csv", "ombud_stats.csv", "pit_bands.csv",
    "sars_releases.csv", "sources_manifest.json", "x_allowlist.csv",
}


CSV_COLUMNS = {
    'metrics.csv': ('metric_id', 'pillar', 'metric_name', 'definition', 'value', 'unit', 'period', 'value_status', 'source_name', 'source_id', 'update_cadence', 'date_checked', 'notes'),
    'nugent_tracker.csv': ('rec_number', 'title', 'legal_label', 'status', 'source_id', 'date_checked'),
    'ombud_stats.csv': ('fiscal_year', 'contacts', 'queries', 'formal_complaints', 'implementation_rate_pct', 'top10_refunds_m', 'systemic_investigations', 'source_id', 'date_checked'),
    'pit_bands.csv': ('taxable_bracket', 'individuals_count', 'individuals_pct', 'taxable_income_bn', 'taxable_income_pct', 'tax_before_relief_bn', 'tax_before_relief_pct', 'final_tax_payable_bn', 'final_tax_payable_pct', 'row_kind', 'period', 'source_id'),
    'sars_releases.csv': ('title', 'url', 'category', 'date_checked', 'source_id', 'publication_date'),
    'x_allowlist.csv': ('account_handle', 'user_id', 'display_name', 'account_type', 'identity_checked_date'),
}

def check_data_files(
    data_dir: Path,
    *,
    private_names: tuple[str, ...] = (),
    internal_terms: tuple[str, ...] = GENERIC_INTERNAL_TERMS,
) -> list[str]:
    """Check every stored data field and reject malformed or unexpected data files."""
    errors: list[str] = []
    present = {p.name for p in data_dir.iterdir()}
    if present != DATA_FILES:
        errors.append("Data: missing or unexpected data files")
    fields: list[tuple[str, str, str]] = []

    def walk_json(name: str, value: Any, key: str = "") -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                fields.append((name, "header", str(k)))
                walk_json(name, v, str(k))
        elif isinstance(value, list):
            for v in value:
                walk_json(name, v, key)
        elif value is not None:
            fields.append((name, key, str(value)))

    for name in sorted(present & DATA_FILES):
        path = data_dir / name
        if path.is_symlink():
            errors.append(f"Data: symbolic link {name}")
            continue
        if name.endswith(".json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            rows = data.get("sources") if isinstance(data, dict) else None
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"Data: {name} has no sources")
            if set(data) != {"sources"} or any(
                not isinstance(row, dict)
                or set(row) != {"id", "url", "http_status", "bytes", "sha256", "fetched_at_sast"}
                for row in rows
            ):
                raise ValueError(f"Data: {name} has unknown or missing fields")
            ids = [row.get("id") for row in rows]
            if not all(ids) or len(ids) != len(set(ids)):
                raise ValueError(f"Data: {name} has missing or duplicate source identifiers")
            walk_json(name, data)
        else:
            with path.open(encoding="utf-8", newline="") as f:
                rows = list(csv.reader(f))
            if len(rows) < 2 or not rows[0]:
                raise ValueError(f"Data: {name} is empty")
            header = rows[0]
            if len(header) != len(set(header)) or not all(header):
                raise ValueError(f"Data: {name} has invalid column names")
            if tuple(header) != CSV_COLUMNS[name]:
                raise ValueError(f"Data: {name} has unknown, missing or reordered columns")
            fields.extend((name, "header", h) for h in header)
            for number, row in enumerate(rows[1:], start=2):
                if len(row) != len(header):
                    raise ValueError(f"Data: {name} row {number} does not match its columns")
                fields.extend((name, h, v) for h, v in zip(header, row))

    for name, column, value in fields:
        found = (
            gate1_privacy(value, private_names=private_names)
            + gate3_neutrality_and_labels(value)
            + gate7_public_and_secrets(value, internal_terms=internal_terms)
        )
        if name == "x_allowlist.csv" and column == "user_id":
            # Public X account identifiers are numeric and are not taxpayer references.
            if not value.isascii() or not value.isdigit():
                found.append("Data: X account identifier must be numeric")
        else:
            found += gate2_taa_confidentiality(text=value)
        errors.extend(f"{name} ({column}): {e}" for e in found)
    return errors


# Statutory references and licence versions are not statistical figures.
REFERENCE_PATTERNS = (
    r"Tax Administration Act 28 of 2011",
    r"\b(?:[Ss]ection|[Ss]ections|ss?)\s+\d+(?:[–-]\d+)?(?:\(\d+\))?",
    r"\bTAA\s+s\s+\d+",
    r"AGPL-3\.0|CC BY-SA 4\.0|CC BY 3\.0|SHA-256",
    r"\bTable\s+4\.5\b",
    r"\b19th Annual\b",
)


def rendered_number_items(page_path: str, rendered: str, shared_privacy: str) -> list[dict[str, Any]]:
    text = rendered.replace(shared_privacy, "")
    body = text[text.index("<body>"):]
    description = re.search(r'<meta name="description" content="([^"]*)"', text)
    if description:
        body += " " + description.group(1)
    # Strip the retrieval time only after checking it against the source records elsewhere.
    body = re.sub(r'<p class="meta">Sources last retrieved:.*?</p>', "", body)
    visible = html.unescape(re.sub(r"<[^>]+>", "; ", body))
    for pattern in REFERENCE_PATTERNS:
        visible = re.sub(pattern, " ", visible)
    return [
        {"kind": "rendered_number", "value": number, "page": page_path}
        for number in dict.fromkeys(numeric_tokens(visible))
    ]


def _swap_directories(staging: Path, destination: Path) -> None:
    """Exchange two directories in one operation where the operating system supports it."""
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    exchange = getattr(libc, "renameat2", None)
    if exchange is not None:
        exchange.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
        exchange.restype = ctypes.c_int
        if exchange(-100, os.fsencode(staging), -100, os.fsencode(destination), 2) == 0:
            return
        error = ctypes.get_errno()
        if error not in {22, 38, 95}:
            raise OSError(error, os.strerror(error), str(destination))
    backup = staging.parent / "previous"
    os.replace(destination, backup)
    try:
        os.replace(staging, destination)
    except BaseException:
        os.replace(backup, destination)
        raise


OUTPUT_DIRECTORIES = frozenset({
    "assets", "corrections", "enforcement", "governance", "headlines",
    "method", "privacy", "tax-base", "where-it-goes",
})
OUTPUT_FILES = frozenset(
    {"index.html", "404.html", "robots.txt", "assets/site.css"}
    | {name + "/index.html" for name in OUTPUT_DIRECTORIES - {"assets"}}
)


def check_output_directory(repo_root: Path, out_dir: Path, site_repo: Path | None = None) -> None:
    """Allow only designated output directories and preserve unrelated files."""
    resolved_repo = repo_root.resolve()
    resolved_out = out_dir.resolve()
    if out_dir.is_symlink() or resolved_out == resolved_repo or resolved_out in resolved_repo.parents:
        raise ValueError("Output directory must not replace the repository or a parent directory")
    if resolved_repo in resolved_out.parents:
        first = resolved_out.relative_to(resolved_repo).parts[0]
        if first != "build-out":
            raise ValueError("Output directory inside the repository must be build-out")

    allowed = [resolved_repo / "build-out"]
    sites = [resolved_repo.parent / "sarswatch-site"]
    if site_repo is not None:
        sites.append(Path(site_repo))
    for site in sites:
        site_root = Path(site)
        public = site_root / "public"
        resolved_public = public.resolve()
        if site_root.is_symlink() or public.is_symlink():
            continue
        if resolved_public == resolved_repo or resolved_repo in resolved_public.parents:
            continue
        allowed.append(resolved_public)

    if resolved_out not in allowed:
        raise ValueError("Output directory must be build-out in this repository or public in the site repository")

    if not out_dir.exists():
        return
    if not out_dir.is_dir():
        raise ValueError("Output directory is not a directory")
    entries = list(out_dir.rglob("*"))
    if not entries:
        return
    for entry in entries:
        relative = entry.relative_to(out_dir).as_posix()
        if entry.is_symlink():
            raise ValueError("Output directory contains a symbolic link; existing content was preserved")
        if entry.is_dir():
            valid = relative in OUTPUT_DIRECTORIES
        else:
            valid = entry.is_file() and relative in OUTPUT_FILES
        if not valid:
            raise ValueError("Output directory contains other files; existing content was preserved")
    index = out_dir / "index.html"
    robots = out_dir / "robots.txt"
    try:
        recognised = (
            index.is_file() and robots.is_file()
            and '<header><p class="brand"><a href="/">SARS Watch SA</a></p>' in index.read_text(encoding="utf-8")
            and robots.read_text(encoding="utf-8") == "User-agent: *" + chr(10) + "Disallow: /" + chr(10)
        )
    except (OSError, UnicodeError):
        recognised = False
    if not recognised:
        raise ValueError("Output directory is not a previous SARS Watch SA build; existing content was preserved")


def build_site(
    repo_root: Path,
    out_dir: Path,
    *,
    private_lists: Path | None = None,
    site_repo: Path | None = None,
    dev: bool = False,
    blocked_names: Path | None = None,
) -> list[Path]:
    check_output_directory(repo_root, out_dir, site_repo)

    configured = os.environ.get("SARSWATCH_PRIVATE_LISTS")
    if private_lists is None and configured is not None:
        if not configured.strip():
            raise ValueError("Private filtering lists are required for this build")
        private_lists = Path(configured)
    private = load_private_lists(
        repo_root, Path(private_lists) if private_lists is not None else None, required=not dev
    )
    private_names = private["private_names"]
    configured_names = os.environ.get("SARSWATCH_BLOCKED_NAMES")
    if blocked_names is None and configured_names is not None:
        blocked_names = Path(configured_names)
    blocked: tuple[str, ...] = ()
    if blocked_names is not None:
        blocked = names_check.load_blocked_names(Path(blocked_names), [repo_root])
        error_list = []
        for data_file in sorted((repo_root / "data").rglob("*")):
            if data_file.is_file() and not data_file.is_symlink():
                if names_check.find_names(data_file.read_text(encoding="utf-8"), blocked):
                    error_list.append(f"Gate 1: blocked name detected in {data_file.name}")
        if error_list:
            raise ValueError(chr(10).join(error_list))
        private_names = tuple(private_names) + tuple(blocked)
    internal_terms = GENERIC_INTERNAL_TERMS + private["internal_terms"]

    data_errors = check_data_files(repo_root / "data", private_names=private_names, internal_terms=internal_terms)
    if data_errors:
        raise ValueError("Build blocked by validation gates:" + chr(10) + chr(10).join(data_errors))

    data_dir = repo_root / "data"
    templates_dir = repo_root / "templates"

    manifest = load_manifest(data_dir / "sources_manifest.json")
    metrics = load_csv(data_dir / "metrics.csv")
    pit_bands = load_csv(data_dir / "pit_bands.csv")
    sars_releases = load_csv(data_dir / "sars_releases.csv")
    ombud_stats = load_csv(data_dir / "ombud_stats.csv")
    nugent_rows = load_csv(data_dir / "nugent_tracker.csv")
    x_allowlist = load_csv(data_dir / "x_allowlist.csv")

    shared_privacy_path = templates_dir / "watch-privacy-shared-pre-go.html"
    shared_privacy_bytes = shared_privacy_path.read_bytes()
    if hashlib.sha256(shared_privacy_bytes).hexdigest() != SHARED_PRIVACY_SHA256:
        raise ValueError("Shared privacy block SHA-256 does not match the pinned hash")
    shared_privacy_html = shared_privacy_bytes.decode("utf-8")

    evidence = load_evidence(repo_root)
    evidence_datasets = {
        "metrics.csv": metrics,
        "pit_bands.csv": pit_bands,
        "ombud_stats.csv": ombud_stats,
    }
    errors: list[str] = []
    errors.extend(gate5_no_invented_numbers(metrics, manifest))
    for eid, extract in evidence["extracts"].items():
        excerpt = str(extract.get("text", ""))
        found = (
            gate1_privacy(excerpt, private_names=private_names)
            + gate2_taa_confidentiality(text=excerpt)
            + gate3_neutrality_and_labels(excerpt)
            + gate7_public_and_secrets(excerpt, internal_terms=internal_terms)
        )
        errors.extend(f"Source extract {eid}: {error}" for error in found)
    listing = evidence["extracts"].get("media_releases", {}).get("text", "")
    listed_titles = [normalise_extract(line) for line in listing.splitlines() if line.strip()]
    if listed_titles != [normalise_extract(row["title"]) for row in sars_releases]:
        errors.append("Gate 5: media releases do not match the source extract")
    errors.extend(gate6_sources_and_paused_outlets(
        [s["url"] for s in manifest.values()] + [r["url"] for r in sars_releases]
    ))
    errors.extend(gate4_quotes_and_x_register(
        allowlist_handles=(r["account_handle"] for r in x_allowlist),
        x_rows=(),
    ))
    for r in x_allowlist:
        h = r["account_handle"].lstrip("@").lower()
        if h in {"fin24", "news24"}:
            errors.append(f"Gate 4: blocked account @{h} present in allowlist")

    if errors:
        raise ValueError("Build blocked by validation gates:\n" + "\n".join(errors))

    by_id = {r["metric_id"]: r for r in metrics}
    by_pillar: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    for r in metrics:
        by_pillar[r["pillar"]].append(r)

    home_cards = [
        ('Net tax revenue (2025/26)', 'tb_net_revenue', 'Actual ·', 'sars_2026_revenue', 'SARS Media Release, 1 April 2026', ''),
        ('PIT above R1 million', 'tb_pit_above_1m', 'Estimate ·', 'treasury_budget_2026_ch4', 'National Treasury Budget Review 2026, February 2026, Table 4.5', ' (2026/27)'),
        ('Large-company CIT share', 'tb_cit_concentration', 'Actual ·', 'sars_2026_taxstats_release', 'National Treasury and SARS, 2026 Tax Statistics, 18 December 2026', ' (2024 tax year)'),
        ('Compliance programme', 'en_compliance_revenue', 'Actual ·', 'sars_2026_taxstats_release', 'National Treasury and SARS, 2026 Tax Statistics, 18 December 2026', ' (2025/26)'),
        ('Illicit-economy loss', 'en_illicit_estimate', 'SARS estimate ·', 'sars_2026_revenue', 'SARS Media Release, 1 April 2026', ''),
        ('Tax Ombud contacts', 'gv_oto_contacts', 'Actual ·', 'pmg_oto_ar_2025_26', 'Office of the Tax Ombud Annual Report 2025/26, via PMG', ''),
    ]
    cards_html = "".join(
        f'<div class="card"><h2>{esc(t)}</h2><p class="val">{esc(by_id[mid]["value"])}</p>'
        f'<p class="meta">{esc(prefix)} {source_link(manifest, sid, label)}{esc(suffix)} '
        f'Checked {esc(by_id[mid]["date_checked"])}</p></div>'
        for t, mid, prefix, sid, label, suffix in home_cards
    )
    home_body = (
        f"<h1>{SITE_NAME}</h1>\n"
        "<p>A fact-first, neutral public record of South Africa's tax base, SARS enforcement and compliance outcomes, official media releases, and revenue-authority governance. Figures compare different things over different periods; every figure carries its publishing body, period, and whether it is an estimate or an actual figure.</p>\n"
        f'<div class="cards">{cards_html}</div>\n'
        "<h2>Sections</h2>\n"
        "<ul>\n"
        '<li><a href="/tax-base/">Tax base concentration</a> — PIT/PAYE income brackets, registered vs expected filers, Company Income Tax and VAT concentration.</li>\n'
        '<li><a href="/enforcement/">Enforcement and the illicit and informal economy</a> — compliance programme outcomes, customs seizures, and official Parliamentary replies, with unpublished breakdowns left blank.</li>\n'
        '<li><a href="/headlines/">Headlines and SARS media releases</a> — direct categorisation of official SARS media releases alongside media framing notes.</li>\n'
        '<li><a href="/governance/">SARS governance</a> — revenue against Budget targets, cost-of-collection ratio, Office of the Tax Ombud outcomes, and the Nugent Commission tracker.</li>\n'
        '<li><a href="/where-it-goes/">Where tax revenue goes</a> — links to sister Watch sites and Auditor-General reports, including the <a href="https://publicfunds.grokforum.site/#/tools" rel="noopener noreferrer">PublicFunds Fuel Price Checker</a>.</li>\n'
        "</ul>\n"
    )

    pit_trs = []
    for row in pit_bands:
        cls = ' style="font-weight:700"' if row["row_kind"] in {"total_above_threshold", "grand_total"} else ""
        pit_trs.append(
            f"<tr{cls}>"
            f"<td>{esc(row['taxable_bracket'])}</td>"
            f'<td class="num">{esc(row["individuals_count"])}</td>'
            f'<td class="num">{esc(row["individuals_pct"] or "—")}</td>'
            f'<td class="num">{esc(row["taxable_income_bn"])}</td>'
            f'<td class="num">{esc(row["final_tax_payable_bn"])}</td>'
            f'<td class="num">{esc(row["final_tax_payable_pct"] or "—")}</td>'
            "</tr>"
        )
    ch4_url = manifest["treasury_budget_2026_ch4"]["url"]
    tax_base_body = (
        "<h1>Tax base concentration</h1>\n"
        "<p>Published figures from the 19th Annual 2026 Tax Statistics (18 December 2026) and National Treasury Budget Review 2026, Chapter 4. Taxpayers with taxable income above R1 million were an estimated 7.7% of the 8 337 861 registered individuals above the tax threshold and an estimated 49.9% of PIT (Budget Review 2026, Table 4.5, 2026/27 estimate).</p>\n"
        + render_metrics_table(by_pillar["tax_base"], manifest, "Tax base indicators (PIT, CIT and VAT)")
        + "\n<h2>Personal Income Tax brackets (Budget Review 2026, Table 4.5)</h2>\n"
        f'<p class="meta">Period: 2026/27 estimate ({status_badge("estimate")}). Source: <a href="{esc(ch4_url)}" rel="noopener noreferrer">National Treasury Budget Review 2026 (February 2026), Chapter 4, Table 4.5</a>.</p>\n'
        "<table><caption>Estimates of individuals and taxable income, 2026/27</caption>"
        "<thead><tr>"
        '<th scope="col">Taxable bracket</th>'
        '<th scope="col" class="num">Registered individuals</th>'
        '<th scope="col" class="num">Share of registered individuals above the tax threshold (%)</th>'
        '<th scope="col" class="num">Taxable income (R bn)</th>'
        '<th scope="col" class="num">Final tax payable (R bn)</th>'
        '<th scope="col" class="num">Share of PIT (%)</th>'
        "</tr></thead>"
        f"<tbody>{''.join(pit_trs)}</tbody></table>\n"
    )

    enforcement_body = (
        "<h1>Enforcement, the illicit economy and the informal economy</h1>\n"
        "<p>Official SARS compliance outcomes, illicit-economy estimates, and Parliamentary replies on informal-economy registration and customs enforcement. Where a figure is missing, the table distinguishes figures that were not published from figures that were not available. Missing figures are not estimated.</p>\n"
        + render_metrics_table(by_pillar["enforcement"], manifest, "Enforcement and illicit/informal economy indicators")
        + "\n<h2>Notes on Parliamentary replies</h2>\n"
        "<ul>\n"
        "<li>SARS lists spaza shops among informal-economy sectors prioritised for registration support (NW4740). SARS says it applies the same VAT rules regardless of nationality and does not keep VAT data by owners' nationality (NW1165 reply).</li>\n"
        "<li>SARS identifies the taxi and e-hailing industry as a priority sector for registration, filing and payment compliance (NW4740). No standalone revenue figure has been published.</li>\n"
        "<li>SARS estimates revenue lost to the illicit economy at well over R100 billion a year (SARS, 1 April 2026).</li>\n"
        "</ul>\n"
    )

    cat_counts = collections.Counter(r["category"] for r in sars_releases)
    cat_labels = {
        "enforcement_customs": "Enforcement, customs and interceptions",
        "revenue_statistics": "Revenue and trade/tax statistics",
        "filing_compliance": "Filing deadlines and compliance notices",
        "institutional_other": "Institutional and other releases",
    }
    cat_trs = "".join(
        f'<tr><td>{esc(cat_labels.get(k, k))}</td><td class="num">{cat_counts.get(k, 0)}</td></tr>'
        for k in ["enforcement_customs", "revenue_statistics", "filing_compliance", "institutional_other"]
    )
    sample_trs = "".join(
        f'<tr><td><a href="{esc(r["url"])}" rel="noopener noreferrer">{esc(r["title"])}</a>'
        f'<br><span class="meta">Published {esc(publication_date(r["publication_date"]))}</span></td>'
        f"<td>{esc(cat_labels.get(r['category'], r['category']))}</td></tr>"
        for r in sars_releases[:15]
    )
    allow_list_items = "".join(
        f"<li>@{esc(r['account_handle'])} — {esc(r['display_name'])} ({esc(r['account_type'].replace('_', ' '))})</li>"
        for r in x_allowlist
    )
    headlines_body = (
        "<h1>Official SARS media releases and headline framing</h1>\n"
        "<p>Headline counts measure media framing, not SARS conduct. This page separates (1) direct counts of SARS's own published media releases from (2) public posts on X from selected news organisations and official accounts.</p>\n\n"
        '<p>For comparisons of media coverage, see <a href="https://mediawatch.grokforum.site/" rel="noopener noreferrer">MediaWatch SA</a>.</p>\n'
        + render_metrics_table(by_pillar["headlines"], manifest, "Media release and headline indicators")
        + "\n<h2>Official SARS media releases (listing page 1, checked 2026-12-29)</h2>\n"
        "<table><caption>Category breakdown of 55 official SARS media releases</caption>"
        '<thead><tr><th scope="col">Category</th><th scope="col" class="num">Count</th></tr></thead>'
        f"<tbody>{cat_trs}</tbody></table>\n"
        "<table><caption>Recent official SARS media releases (first 15 listed)</caption>"
        '<thead><tr><th scope="col">Release title</th><th scope="col">Category</th></tr></thead>'
        f"<tbody>{sample_trs}</tbody></table>\n"
        '<h2 id="x-register">X warning-headline register</h2>\n'
        '<p>No posts from X are currently collected or published on this page. When collection starts, each entry will show only a short, exact quotation of the headline, the account that posted it, the date and a direct link to the post on X. Each post will be checked every week. If a post is deleted, edited, withheld or made private, the quotation will be removed or updated, and it will be removed within 24 hours of a request from X or the account owner. Posts will not be embedded, offered as a downloadable dataset or used to train artificial intelligence models. The websites of news outlets are not collected.</p>\n'
        f"<h3>Accounts selected for this register ({len(x_allowlist)})</h3>\n"
        f"<ul>{allow_list_items}</ul>\n"
    )

    ombud_trs = "".join(
        "<tr>"
        f"<td>{esc(r['fiscal_year'])}</td>"
        f'<td class="num">{esc(r["contacts"])}</td>'
        f'<td class="num">{esc(r["queries"] or "Not recorded here")}</td>'
        f'<td class="num">{esc(r["formal_complaints"])}</td>'
        f'<td class="num">{esc(r["implementation_rate_pct"] + "%" if r["implementation_rate_pct"] else "Not recorded here")}</td>'
        f'<td class="num">R{esc(r["top10_refunds_m"])}m</td>'
        f"<td>{esc(r['systemic_investigations'])}</td>"
        "</tr>"
        for r in ombud_stats
    )
    nugent_url = manifest["presidency_nugent_report"]["url"]
    governance_body = (
        "<h1>SARS governance</h1>\n"
        "<p>Revenue performance against Budget targets, cost-of-collection ratio, Office of the Tax Ombud annual outcomes, and Nugent Commission governance records.</p>\n"
        + render_metrics_table(by_pillar["governance"], manifest, "Governance indicators")
        + "\n<h2>Office of the Tax Ombud annual outcomes</h2>\n"
        "<p>Tax Ombud recommendations are not legally binding. The eFiling Profile Hijacking systemic investigation is described as ongoing at the end of 2025/26, not as a final finding.</p>\n"
        "<table><caption>Office of the Tax Ombud reported annual figures</caption>"
        "<thead><tr>"
        '<th scope="col">Fiscal year</th>'
        '<th scope="col" class="num">Contacts</th>'
        '<th scope="col" class="num">Queries</th>'
        '<th scope="col" class="num">Formal complaints</th>'
        '<th scope="col" class="num">Implementation rate</th>'
        '<th scope="col" class="num">Top-10 refunds</th>'
        '<th scope="col">Systemic investigations</th>'
        "</tr></thead>"
        f"<tbody>{ombud_trs}</tbody></table>\n"
        '<p class="meta">Source: ' + source_link(manifest, "pmg_oto_ar_2025_26", "Office of the Tax Ombud Annual Report 2025/26, via PMG")
        + '. Checked ' + esc(", ".join(sorted({r["date_checked"] for r in ombud_stats}))) + '.</p>'
        + '<p>&quot;Not recorded here&quot; means that SARS Watch SA has not recorded a figure for this entry.</p>' + chr(10)
        + "<h2>Nugent Commission (Final Report, 11 December 2018)</h2>\n"
        f'<p>Findings of the Commission of Inquiry into Tax Administration and Governance by SARS are labelled <span class="label">Commission finding (not a court finding)</span>. They do not bind the President or SARS. On 1 April 2026 SARS stated that the 27 recommendations are substantially implemented; that statement is attributed to SARS. Individual recommendation statuses without a verified item-level public source are recorded as unknown ({len(nugent_rows)} recommendations tracked against <a href="{esc(nugent_url)}" rel="noopener noreferrer">Nugent Commission Final Report (11 December 2018)</a>).</p>\n'
    )

    where_body = (
        "<h1>Where tax revenue goes</h1>\n"
        "<p>SARS Watch SA tracks tax-base concentration, revenue collection, enforcement and revenue-authority governance. Public spending, procurement, state-owned entities, fuel levies and audit findings are tracked on their dedicated Watch sites and primary official portals below without duplication.</p>\n"
        "<ul>\n"
        '<li><a href="https://publicfunds.grokforum.site/" rel="noopener noreferrer">PublicFunds SA</a> — municipal and departmental expenditure, tender risk flags, and the <a href="https://publicfunds.grokforum.site/#/tools" rel="noopener noreferrer">Fuel Price and Levy Checker</a>.</li>\n'
        '<li><a href="https://tenderwatch.grokforum.site/" rel="noopener noreferrer">TenderWatch SA</a> — public procurement awards and supplier patterns.</li>\n'
        '<li><a href="https://entitywatch.grokforum.site/" rel="noopener noreferrer">EntityWatch SA</a> — South African public entities, boards, financials and audit outcomes.</li>\n'
        '<li><a href="https://zondowatch.grokforum.site/" rel="noopener noreferrer">ZondoWatch SA</a> — State Capture Commission findings and implementation tracking.</li>\n'
        '<li><a href="https://lawwatch.grokforum.site/" rel="noopener noreferrer">LawWatch SA</a> — South African statutes, clauses and court rulings.</li>\n'
        '<li><a href="https://politicianwatch.grokforum.site/" rel="noopener noreferrer">PoliticianWatch SA</a> — public officials, parliamentary records and accountability.</li>\n'
        '<li><a href="https://crimewatch.grokforum.site/" rel="noopener noreferrer">CrimeWatch SA</a> — South African Police Service crime statistics and records.</li>\n'
        '<li><a href="https://www.agsa.co.za/" rel="noopener noreferrer">Auditor-General of South Africa (AGSA)</a> — Auditor-General findings on irregular, fruitless and wasteful expenditure in PFMA and MFMA general reports.</li>\n'
        "</ul>\n"
    )

    src_trs = "".join(
        "<tr>"
        f'<td><a href="{esc(s["url"])}" rel="noopener noreferrer">{esc(SOURCE_NAMES[s["id"]])}</a></td>'
        f'<td class="num">{esc(str(s["http_status"]))}</td>'
        f"<td>{esc(s['fetched_at_sast'])}</td>"
        f"<td><code>{esc(s['sha256'])}</code></td>"
        "</tr>"
        for s in manifest.values()
    )
    method_body = (
        "<h1>Methodology</h1>\n"
        "<h2>Primary official sources</h2>\n"
        "<p>Every figure on SARS Watch SA is drawn from a published official record (SARS, National Treasury, the Office of the Tax Ombud, Parliament via PMG, or The Presidency) and recorded with its source URL, the time it was retrieved and a digital fingerprint (SHA-256 hash) of the downloaded file. Each figure states its period and whether it is an actual figure, an estimate, or a reported status. Unpublished breakdowns are displayed as Not published by SARS/Treasury. Figures that could not be checked are displayed as Not available when checked. Missing figures are never inferred or filled from secondary sources.</p>\n"
        "<h2>Taxpayer confidentiality and small-cell suppression</h2>\n"
        "<p>SARS Watch SA uses published aggregate statistics and public court judgments only. It never solicits, stores or publishes individual taxpayer records or non-public taxpayer information. The Tax Administration Act 28 of 2011 requires SARS officials to keep taxpayer information secret (section 69). The following suppression is SARS Watch SA's own precaution; the Act does not set a minimum cell size. Any statistical cell derived by this project with fewer than 10 taxpayers (n &lt; 10), or where one taxpayer dominates the value or could be identified by combining public sources, is suppressed. Small cells published by SARS may be republished only as published by SARS with attribution. Individual taxpayers are never named unless convicted by a court or named in a public court judgment that itself names them; anonymised Tax Court appellants under TAA s 132 are never identified.</p>\n"
        "<h2>Separate legal status labels</h2>\n"
        "<p>Legal and institutional statuses are never merged. Findings of commissions of inquiry are labelled Commission finding (not a court finding); Tax Ombud recommendations are labelled not legally binding; criminal allegations stay Alleged until a court rules.</p>\n"
        "<h2>How the site is updated</h2>\n"
        '<p>Regular updates of existing figures, counts of official SARS media releases and new headline entries are checked automatically against these rules before publication. Any new named person, new type of information, new source, new X account, change to the method, or summary of a court judgment is reviewed separately before publication.</p>\n'
        "<h2>Record of primary sources checked</h2>\n"
        "<table><caption>Primary source snapshots verified on 29 December 2026</caption>"
        '<thead><tr><th scope="col">Source</th><th scope="col" class="num">HTTP</th><th scope="col">Fetched (SAST)</th><th scope="col">SHA-256</th></tr></thead>'
        f"<tbody>{src_trs}</tbody></table>\n"
    )

    about_this_site = (
        '<section id="about-this-site">\n'
        "<h2>About this site</h2>\n\n"
        "<h3>What this site is</h3>\n"
        '<p>SARS Watch SA is a neutral public record of South Africa\'s tax base, SARS enforcement and compliance outcomes, official media releases, and revenue-authority governance. Its methodology is published on the <a href="/method/">Method</a> page.</p>\n\n'
        "<h3>Sources</h3>\n"
        "<ul>\n"
        '<li><a href="https://www.sars.gov.za/" rel="noopener noreferrer">South African Revenue Service (SARS)</a> — annual Tax Statistics, revenue media releases, and official media-release listings.</li>\n'
        '<li><a href="https://www.treasury.gov.za/" rel="noopener noreferrer">National Treasury</a> — annual Budget Review Chapter 4 tax tables.</li>\n'
        '<li><a href="https://www.taxombud.gov.za/" rel="noopener noreferrer">Office of the Tax Ombud</a> — annual reports (including Parliament/PMG mirrors) and systemic investigation notices.</li>\n'
        '<li><a href="https://pmg.org.za/" rel="noopener noreferrer">Parliamentary Monitoring Group (PMG)</a> — official Parliamentary questions and Minister of Finance replies (PMG-authored summaries credited under CC BY 3.0 ZA).</li>\n'
        '<li><a href="https://www.thepresidency.gov.za/" rel="noopener noreferrer">The Presidency</a> — Nugent Commission Final Report (11 December 2018).</li>\n'
        "<li>Public X posts from selected media outlet and official accounts, when headline collection is enabled under X's terms. Outlet websites are never fetched or scraped.</li>\n"
        "</ul>\n\n"
        "<h3>What this site publishes and holds</h3>\n"
        "<p>This site publishes aggregate tax, enforcement and governance figures from official records. It does not solicit, store or publish individual taxpayer assessments, returns, statements or leaked datasets. Any private taxpayer record sent to this project is kept out of site data and routed for deletion.</p>\n"
        "<p>For the X warning-headline register, only a short verbatim headline quote, account attribution, date, and direct link to the X post are displayed. No X posts are embedded, and no downloadable dataset of post text is published. Stored posts are kept outside the public site, re-checked weekly for deletion, edits or account protection, and removed within 24 hours of a request from X or the account owner. Stored posts are not used to train artificial intelligence models. Deleted or protected X posts are permanently removed and are never restored by a repository rollback.</p>\n\n"
        "<h3>Names and masking on this site</h3>\n"
        "<ul>\n"
        '<li>Section 69 of the Tax Administration Act 28 of 2011 requires current and former SARS officials to keep taxpayer information secret. SARS Watch SA republishes only official aggregate statistics and court judgments that have already been published. As a further precaution, and as good practice rather than a threshold set by that Act, SARS Watch SA suppresses any statistical cell it derives itself with fewer than 10 taxpayers (n &lt; 10), or in which one taxpayer dominates or could be identified. Small cells that SARS has published are shown only exactly as SARS published them, with attribution.</li>\n'
        "<li>Individual taxpayers are never named unless convicted by a court or named in a public court judgment that itself names them. Anonymised Tax Court appellants (TAA s 132) are never identified from other sources.</li>\n"
        "<li>Public officials are named only in their public official role, with official sources, and never with private contact details.</li>\n"
        "</ul>\n\n"
        "<h3>Scores, ratings and replies</h3>\n"
        "<p>This site does not publish scores or ratings.</p>\n\n"
        "<h3>Visitor counter</h3>\n"
        "<p>Every page on this site includes a single no-JavaScript GoatCounter image pixel (<code>grokforum.goatcounter.com</code>) to count page loads without cookies or personal tracking. No visitor count badge is displayed while public counts are disabled.</p>\n\n"
        "<h3>How long information stays</h3>\n"
        "<p>Aggregate official statistics remain on the site as part of the public fiscal record, updated when new official editions are published. Quoted X headlines remain only while the underlying post stays public and available on X, and are removed when deleted, protected, or requested.</p>\n\n"
        "<h3>Corrections on this site</h3>\n"
        '<p>To report an error in a figure, attribution or link, or to request removal of a quoted post, write to <a href="mailto:privacy@grokforum.site">privacy@grokforum.site</a>. See also the <a href="/corrections/">Corrections</a> page. SARS Watch SA cannot assist with personal tax disputes; for SARS service complaints, contact the <a href="https://www.taxombud.gov.za/" rel="noopener noreferrer">Office of the Tax Ombud</a>.</p>\n'
        "</section>"
    )
    privacy_body = "<h1>Privacy notice</h1>\n" + shared_privacy_html + "\n" + about_this_site

    corrections_body = (
        "<h1>Corrections and complaints</h1>\n"
        "<blockquote><p>SARS Watch publishes public figures and does not give tax advice. It cannot help with a personal tax return, assessment, refund, objection or dispute. For complaints about SARS service or procedure, contact the Office of the Tax Ombud at taxombud.gov.za. To report an error in a figure on this site, write to privacy@grokforum.site.</p></blockquote>\n"
        '<p>Send factual corrections, source updates, or removal requests to <a href="mailto:privacy@grokforum.site">privacy@grokforum.site</a>, stating the page URL, the figure or text in question, and the primary source link. Confirmed errors are corrected or removed promptly. See our <a href="/privacy/">Privacy notice</a> for full complaints and rights details.</p>\n'
        '<p>For complaints about SARS service, procedural or administrative matters, contact the <a href="https://www.taxombud.gov.za/" rel="noopener noreferrer">Office of the Tax Ombud</a>.</p>\n'
    )

    pages = [
        ("/", "Home", "Fact-first, neutral public tracker of South Africa's tax base, SARS enforcement and governance.", home_body),
        ("/tax-base/", "Tax base", "South Africa PIT/PAYE, CIT and VAT concentration from official SARS and National Treasury publications.", tax_base_body),
        ("/enforcement/", "Enforcement", "SARS compliance programme outcomes, illicit-economy estimates, and Parliamentary replies.", enforcement_body),
        ("/headlines/", "Headlines", "Direct categorisation of official SARS media releases and media framing notes.", headlines_body),
        ("/governance/", "Governance", "SARS revenue performance, cost of collection, Office of the Tax Ombud and Nugent Commission tracker.", governance_body),
        ("/where-it-goes/", "Where it goes", "Links to PublicFunds, TenderWatch, EntityWatch, ZondoWatch and Auditor-General reports.", where_body),
        ("/method/", "Method", "Methodology, taxpayer confidentiality, small-cell suppression and primary sources.", method_body),
        ("/privacy/", "Privacy notice", "Watch network shared privacy rules and SARS Watch SA privacy notice.", privacy_body),
        ("/corrections/", "Corrections", "How to report an error on SARS Watch SA or contact the Office of the Tax Ombud.", corrections_body),
    ]

    not_found_body = (
        "<h1>Page not found</h1>\n"
        '<p>There is no page at this address. Go to the <a href="/">Home</a> page or use the navigation above.</p>'
    )
    pages.append(("/404/", "Page not found", "The requested page was not found on SARS Watch SA.", not_found_body))

    if not manifest:
        raise ValueError("No source records found")
    latest = None
    for source in manifest.values():
        stamp = datetime.datetime.fromisoformat(source["fetched_at_sast"])
        if stamp.tzinfo is None:
            raise ValueError("Source retrieval time has no time zone")
        if latest is None or stamp > latest:
            latest = stamp
    sast = datetime.timezone(datetime.timedelta(hours=2))
    updated = latest.astimezone(sast).isoformat()

    supplementary = supplementary_figures({
        "pit_bands.csv": pit_bands,
        "ombud_stats.csv": ombud_stats,
        "nugent_tracker.csv": nugent_rows,
    })
    releases = supplementary_figures({"sars_releases.csv": sars_releases})

    # Validate every page before replacing the previous build.
    rendered_pages = {}
    displayed: list[dict[str, Any]] = supplementary + releases
    category_counts = collections.Counter(r["category"] for r in sars_releases)
    derived_values = [
        len(sars_releases), len(x_allowlist), len(nugent_rows),
        min(15, len(sars_releases)), 1, *category_counts.values(),
    ]
    displayed.extend({"kind": "derived", "value": str(v)} for v in derived_values)
    for source in manifest.values():
        stamp = datetime.datetime.fromisoformat(source["fetched_at_sast"])
        displayed.append({"kind": "derived", "value": str(stamp.year)})
    displayed.extend({"kind": "derived", "value": name} for name in SOURCE_NAMES.values())
    recorded_dates = set(re.findall(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", "".join(
        path.read_text(encoding="utf-8") for path in sorted(data_dir.iterdir())
    )))
    displayed.extend({"kind": "derived", "value": publication_date(day)} for day in sorted(recorded_dates))

    def page_gate_errors(page_path: str, rendered: str) -> list[str]:
        errors = (
            gate1_privacy(rendered, private_names=private_names)
            + gate2_taa_confidentiality(text=rendered)
            + gate3_neutrality_and_labels(rendered)
            + gate4_quotes_and_x_register(html_text=rendered)
            + gate7_public_and_secrets(rendered, internal_terms=internal_terms)
            + check_shell(rendered, page_path, updated)
        )
        class LinkParser(HTMLParser):
            def handle_starttag(self, tag, attrs):
                for key, value in attrs:
                    if key in {"href", "src"} and value and not value.startswith(("/", "#", "mailto:")):
                        errors.extend(gate6_sources_and_paused_outlets([value]))
        LinkParser().feed(rendered)
        if blocked and names_check.find_names(rendered, blocked):
            errors.append("Gate 1: blocked name detected in public output")
        return errors

    page_paths: dict[str, str] = {}
    for page_path, title, desc, body in pages:
        if page_path in {"/", "/tax-base/", "/enforcement/", "/headlines/", "/governance/", "/method/"}:
            body, count = re.subn(r"</h1>\n?", lambda m: "</h1>" + chr(10) + DISCLAIMER_HTML, body, count=1)
            if count != 1:
                raise ValueError(f"Page {page_path} has no main heading")
        rendered = render_page(path=page_path, title=title, description=desc, body_html=body, updated=updated)
        page_errors = page_gate_errors(page_path, rendered)
        if page_errors:
            raise ValueError(f"Page {page_path} failed output gates: {page_errors}")
        displayed.extend(rendered_number_items(page_path, rendered, shared_privacy_html))
        if page_path == "/":
            relative = "index.html"
        elif page_path == "/404/":
            relative = "404.html"
        else:
            relative = page_path.strip("/") + "/index.html"
        rendered_pages[relative] = rendered
        page_paths[relative] = page_path

    figure_errors = gate5_no_invented_numbers(
        metrics, manifest, displayed_figures=displayed,
        source_evidence=evidence, evidence_datasets=evidence_datasets,
    )
    figure_errors.extend(check_rendered_evidence(rendered_pages, metrics, pit_bands, ombud_stats))
    if figure_errors:
        raise ValueError("Build blocked by validation gates:" + chr(10) + chr(10).join(figure_errors))

    out_dir.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="." + out_dir.name + "-", dir=out_dir.parent) as temporary:
        staging = Path(temporary) / "site"
        staging.mkdir(mode=0o755)
        staging.chmod(0o755)
        (staging / "assets").mkdir(mode=0o755)
        (staging / "assets" / "site.css").write_text(CSS_TEXT, encoding="utf-8")
        (staging / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
        for relative, rendered in rendered_pages.items():
            dest = staging / relative
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(rendered, encoding="utf-8")

        # Recheck the files actually written before making them visible.
        for relative, rendered in rendered_pages.items():
            saved = (staging / relative).read_text(encoding="utf-8")
            staged_errors = page_gate_errors(page_paths[relative], saved)
            if saved != rendered or staged_errors:
                raise ValueError(f"Page {page_paths[relative]} failed staged output gates: {staged_errors}")
        for relative in ("assets/site.css", "robots.txt"):
            asset_errors = gate7_public_and_secrets(
                (staging / relative).read_text(encoding="utf-8"), internal_terms=internal_terms
            )
            if asset_errors:
                raise ValueError(f"File {relative} failed output gates: {asset_errors}")

        # Check again in case the destination changed during the build.
        check_output_directory(repo_root, out_dir, site_repo)
        if out_dir.exists():
            _swap_directories(staging, out_dir)
        else:
            os.replace(staging, out_dir)

    return [out_dir / "assets" / "site.css", out_dir / "robots.txt"] + [
        out_dir / relative for relative in rendered_pages
    ]


def check_rendered_evidence(
    rendered_pages: dict[str, str],
    metrics: list[dict[str, str]],
    pit_bands: list[dict[str, str]],
    ombud_stats: list[dict[str, str]],
) -> list[str]:
    """Check that page cells display the figures verified against source extracts."""
    errors: list[str] = []
    combined = chr(10).join(rendered_pages.values())

    class Cards(HTMLParser):
        def __init__(self):
            super().__init__()
            self.cards: dict[str, list[str]] = collections.defaultdict(list)
            self.capture: str | None = None
            self.parts: list[str] = []
            self.heading = ""

        def handle_starttag(self, tag, attrs):
            if tag == "h2" or (tag == "p" and ("class", "val") in attrs):
                self.capture = tag
                self.parts = []

        def handle_endtag(self, tag):
            if tag == self.capture:
                value = "".join(self.parts).strip()
                if tag == "h2":
                    self.heading = value
                else:
                    self.cards[self.heading].append(value)
                self.capture = None

        def handle_data(self, data):
            if self.capture:
                self.parts.append(data)

    for row in metrics:
        value = (row.get("value") or "").strip()
        if not value:
            continue
        prefix = (
            f'<td><strong>{esc(row["metric_name"])}</strong><br>'
            f'<span class="meta">{esc(row["notes"])}</span></td>'
        )
        occurrences = combined.count(prefix)
        if occurrences == 0 or combined.count(prefix + f"<td>{esc(value)}</td>") != occurrences:
            errors.append(f"Gate 5: displayed value for {row['metric_id']} does not match its source evidence")

    by_id = {row["metric_id"]: row for row in metrics}
    parser = Cards()
    parser.feed(rendered_pages.get("index.html", ""))
    cards = {
        "Net tax revenue (2025/26)": "tb_net_revenue",
        "PIT above R1 million": "tb_pit_above_1m",
        "Large-company CIT share": "tb_cit_concentration",
        "Compliance programme": "en_compliance_revenue",
        "Illicit-economy loss": "en_illicit_estimate",
        "Tax Ombud contacts": "gv_oto_contacts",
    }
    for title, mid in cards.items():
        if parser.cards.get(title) != [(by_id[mid].get("value") or "").strip()]:
            errors.append(f"Gate 5: home card for {mid} does not match its source evidence")

    def num(value):
        return f'<td class="num">{esc(value)}</td>'

    for row in pit_bands:
        expected = f"<td>{esc(row['taxable_bracket'])}</td>" + "".join(
            num(row[field] if not field.endswith("_pct") else (row[field] or "—"))
            for field in (
                "individuals_count", "individuals_pct", "taxable_income_bn",
                "final_tax_payable_bn", "final_tax_payable_pct",
            )
        ) + "</tr>"
        if rendered_pages.get("tax-base/index.html", "").count(expected) != 1:
            errors.append(f"Gate 5: displayed personal income tax row {row['taxable_bracket']} does not match its source evidence")

    for row in ombud_stats:
        rate = row["implementation_rate_pct"]
        expected = (
            f"<tr><td>{esc(row['fiscal_year'])}</td>"
            + num(row["contacts"])
            + num(row["queries"] or "Not recorded here")
            + num(row["formal_complaints"])
            + num(rate + "%" if rate else "Not recorded here")
            + num("R" + row["top10_refunds_m"] + "m")
            + f"<td>{esc(row['systemic_investigations'])}</td></tr>"
        )
        if rendered_pages.get("governance/index.html", "").count(expected) != 1:
            errors.append(f"Gate 5: displayed Tax Ombud row {row['fiscal_year']} does not match its source evidence")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the SARS Watch SA static site.")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--private-lists", type=Path, default=None,
                        help="JSON file outside the repository containing private filtering lists")
    parser.add_argument("--site-repo", type=Path, default=None,
                        help="Site repository whose public directory may be used as output")
    parser.add_argument("--dev", action="store_true",
                        help="Build a development preview without private filtering lists; do not publish this output")
    parser.add_argument("--blocked-names", type=Path, default=None,
                        help="Private blocked-names file outside the repository, one name per line")
    args = parser.parse_args()
    written = build_site(args.repo, args.out, private_lists=args.private_lists, site_repo=args.site_repo, dev=args.dev, blocked_names=args.blocked_names)
    print(f"Built {len(written)} files in {args.out}")


if __name__ == "__main__":
    main()
