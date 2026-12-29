"""Fail-closed validation gates and change classifier for SARS Watch SA."""

from __future__ import annotations

import csv
import datetime
import html
import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Iterable

ALLOWED_EMAILS = frozenset({"privacy@grokforum.site"})

PAUSED_OUTLET_DOMAINS = frozenset({
    "timeslive.co.za",
    "businesslive.co.za",
    "sowetanlive.co.za",
    "iol.co.za",
    "citizen.co.za",
    "sundaytimes.co.za",
    "news24.com",
    "fin24.com",
})

BLOCKED_X_ACCOUNTS = frozenset({
    "fin24",
    "news24",
})

ALLOWED_LEGAL_LABELS = frozenset({
    "Commission finding (not a court finding)",
    "Charged (alleged)",
    "Withdrawn",
    "Struck off the roll",
    "Acquitted",
    "Convicted",
    "Convicted on plea (s 105A)",
    "Civil recovery",
    "Civil settlement",
    "Tax Ombud systemic recommendation (not legally binding)",
})

EDITORIAL_TARGETING_PATTERNS = (
    re.compile(r"\bsars\s+(?:unlawfully|corruptly|unfairly)\s+targets?\b", re.I),
    re.compile(r"\bcorrupt\s+sars\b", re.I),
    re.compile(r"\bpaye\s+earners\s+carry\s+the\s+country\b", re.I),
    re.compile(r"\bsqueezed\s+middle\b", re.I),
    re.compile(r"\brampant\s+government\s+wastage\b", re.I),
    re.compile(r"\btaxi\s+industry\s+avoids\s+tax\b", re.I),
)

NATIONALITY_ETHNICITY_FRAMING_PATTERNS = (
    re.compile(r"\bforeign[-\s]?owned\s+spaza\b", re.I),
    re.compile(r"\bforeign\s+nationals?\s+(?:evad|avoid|dodge|cheat)\w*\s+(?:tax|vat)\b", re.I),
    re.compile(r"\bimmigrant\s+(?:traders?|shops?)\s+(?:evad|avoid|dodge)\w*\b", re.I),
)

MERGED_LABEL_PATTERN = re.compile(
    r"\b(?:alleged|charged)\s*[/&-]\s*(?:convicted|proven|guilty)\b",
    re.I,
)

CHILD_SCHOOL_PATTERN = re.compile(
    r"\b(?:minor\s+child|schoolchild|learner\s+at|pupil\s+at|primary\s+school|high\s+school|hoerskool|laerskool)\b",
    re.I,
)

EMAIL_PATTERN = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SA_ID_PATTERN = re.compile(r"(?<!\d)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{4}[01]\d{2}(?!\d)")
SARS_TAX_REF_PATTERN = re.compile(r"(?:tax\s*(?:ref|reference|number|no\.?)|it\s*ref)[^\d]{0,12}\d{10}\b|\b[01239]\d{9}\b", re.I)
ANONYMISED_APPELLANT_ID_PATTERN = re.compile(
    r"\b(?:[Aa]ppellant\s+[A-Z]{1,3}|[Tt]axpayer\s+[A-Z]{1,3})\s+(?:is|was|identified\s+as|named\s+as)\s+[A-Z][a-z]+\s+[A-Z][a-z]+\b"
)
TAXPAYER_RECORD_PATTERN = re.compile(
    r"\b(?:ita34|irp5|it3\([ab]\)|notice\s+of\s+assessment|statement\s+of\s+account\s+for\s+taxpayer|taxpayer\s+assessment\s+attached)\b",
    re.I,
)
SECRET_PATTERN = re.compile(
    r"(?:ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AKIA[0-9A-Z]{16}|-----BEGIN\s+(?:RSA|EC|OPENSSH|PRIVATE)\s+KEY-----)"
)
EMBED_OR_IFRAME_PATTERN = re.compile(r"""<(?:iframe|blockquote[^>]+class=["']twitter-tweet|script[^>]+platform\.twitter\.com)""", re.I)


def normalise_text(text: str) -> str:
    """Strip HTML tags, decode entities, and remove Unicode format (Cf) characters."""
    unescaped = html.unescape(text or "")
    stripped = re.sub(r"<[^>]+>", " ", unescaped)
    no_cf = "".join(ch for ch in stripped if unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", no_cf).strip()


def gate1_privacy(
    text: str,
    *,
    private_names: Iterable[str] = (),
    allow_emails: Iterable[str] = ALLOWED_EMAILS,
) -> list[str]:
    """Gate 1: case-insensitive privacy, POPIA, child/school, and TAA s 132 checks."""
    errors: list[str] = []
    norm = normalise_text(text)
    low = norm.lower()
    allowed = {e.lower() for e in allow_emails}

    for name in private_names:
        cleaned = normalise_text(name).lower()
        if cleaned and re.search(r"(?<!\w)" + re.escape(cleaned) + r"(?!\w)", low):
            errors.append("Gate 1: private person name detected")

    if CHILD_SCHOOL_PATTERN.search(norm):
        errors.append("Gate 1: child or school reference detected")

    if SA_ID_PATTERN.search(norm):
        errors.append("Gate 1: South African identity number pattern detected")

    for match in EMAIL_PATTERN.findall(norm):
        if match.lower() not in allowed:
            errors.append("Gate 1: unallowlisted email address detected")

    if ANONYMISED_APPELLANT_ID_PATTERN.search(norm):
        errors.append("Gate 1: identification of anonymised Tax Court appellant (TAA s 132)")

    return errors


def gate2_taa_confidentiality(
    *,
    text: str = "",
    cells: Iterable[dict[str, Any]] = (),
    attachment_text: str = "",
) -> list[str]:
    """Gate 2: TAA ss 67-69 confidentiality, small-cell suppression, and dominance checks."""
    errors: list[str] = []
    norm = normalise_text(text)
    if SARS_TAX_REF_PATTERN.search(norm):
        errors.append("Gate 2: SARS 10-digit tax reference number pattern detected")

    if TAXPAYER_RECORD_PATTERN.search(norm) or TAXPAYER_RECORD_PATTERN.search(normalise_text(attachment_text)):
        errors.append("Gate 2: taxpayer assessment or private taxpayer record must not be stored; route for deletion")

    for cell in cells:
        count = cell.get("n")
        derived = bool(cell.get("derived", True))
        exact_sars = bool(cell.get("as_published_by_sars", False))
        source_url = (cell.get("source_url") or "").strip()
        dominant_share = cell.get("dominant_share")
        if count is not None and count < 10:
            if derived or not (exact_sars and source_url.startswith("https://")):
                errors.append(f"Gate 2: derived small cell (n={count} < 10) must be suppressed")
        if derived and dominant_share is not None and float(dominant_share) >= 0.5:
            errors.append("Gate 2: derived cell dominated by one taxpayer must be suppressed and routed to normal change")

    return errors


def gate3_neutrality_and_labels(
    text: str,
    *,
    legal_labels: Iterable[str] = (),
) -> list[str]:
    """Gate 3: neutrality, separate legal labels, and non-editorial framing."""
    errors: list[str] = []
    norm = normalise_text(text)
    for rx in EDITORIAL_TARGETING_PATTERNS:
        if rx.search(norm):
            errors.append("Gate 3: editorial or targeting phrasing detected")
    for rx in NATIONALITY_ETHNICITY_FRAMING_PATTERNS:
        if rx.search(norm):
            errors.append("Gate 3: nationality or ethnicity framing detected")
    if MERGED_LABEL_PATTERN.search(norm):
        errors.append("Gate 3: merged legal status label detected")
    for label in legal_labels:
        if label not in ALLOWED_LEGAL_LABELS:
            errors.append(f"Gate 3: unrecognised legal status label: {label}")
    return errors


def gate4_quotes_and_x_register(
    *,
    x_rows: Iterable[dict[str, Any]] = (),
    allowlist_handles: Iterable[str] = (),
    html_text: str = "",
    downloadable_files: Iterable[str] = (),
    quotes: Iterable[dict[str, str]] = (),
    source_texts: dict[str, str] | None = None,
    now_utc: datetime.datetime | None = None,
    owner_confirmed_handles: Iterable[str] = (),
    tombstoned_post_ids: Iterable[str] = (),
) -> list[str]:
    """Gate 4: verbatim quotes, X allowlist, weekly availability re-check, and rollback safety."""
    errors: list[str] = []
    allowed = {h.lstrip("@").lower() for h in allowlist_handles}
    confirmed = {h.lstrip("@").lower() for h in owner_confirmed_handles}
    tombstones = {str(pid) for pid in tombstoned_post_ids}
    now = now_utc or datetime.datetime.now(datetime.timezone.utc)

    if EMBED_OR_IFRAME_PATTERN.search(html_text or ""):
        errors.append("Gate 4: embedded X post or iframe is prohibited")

    for fname in downloadable_files:
        low = Path(fname).name.lower()
        if "x_headline" in low or ("post" in low and low.endswith(".csv")):
            errors.append("Gate 4: downloadable dataset containing X post text is prohibited")

    for row in x_rows:
        handle = (row.get("account_handle") or "").lstrip("@").lower()
        post_id = str(row.get("post_id") or "").strip()
        post_url = (row.get("post_url") or "").strip()
        account_type = (row.get("account_type") or "").strip().lower()
        status = (row.get("availability_status") or "public").strip().lower()
        checked_at = (row.get("last_checked_at") or "").strip()

        if handle in BLOCKED_X_ACCOUNTS and handle not in confirmed:
            errors.append(f"Gate 4: blocked account @{handle} requires owner confirmation")
        if account_type == "private_individual":
            errors.append("Gate 4: private individual X post is prohibited")
        if handle not in allowed:
            errors.append(f"Gate 4: X account @{handle} is not in the allowlist")
        if not post_url.startswith("https://"):
            errors.append("Gate 4: X register row is missing a valid post_url")
        if post_id and post_id in tombstones:
            errors.append(f"Gate 4: deleted or protected X post {post_id} must never be restored by a rollback")
        if status in {"deleted", "protected", "suspended", "withheld", "edited", "check_failed"}:
            errors.append(f"Gate 4: X post {post_id or handle} is unavailable ({status}); do not publish stale quote")
        if checked_at:
            try:
                dt = datetime.datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                if (now - dt).total_seconds() > 7 * 86400:
                    errors.append(f"Gate 4: X post {post_id} availability check is older than 7 days")
            except ValueError:
                errors.append(f"Gate 4: invalid last_checked_at timestamp on X post {post_id}")
        else:
            errors.append(f"Gate 4: X post {post_id or handle} has not been availability-checked")

    if source_texts is not None:
        for q in quotes:
            sid = q.get("source_id", "")
            quote_text = q.get("quote", "")
            src = source_texts.get(sid)
            if src is None or normalise_text(quote_text) not in normalise_text(src):
                errors.append(f"Gate 4: quoted text does not match pinned source snapshot ({sid})")

    return errors


def gate5_no_invented_numbers(
    metrics: Iterable[dict[str, str]],
    manifest_by_id: dict[str, dict[str, Any]],
    *,
    displayed_figures: Iterable[dict[str, Any]] = (),
    fuel_check: dict[str, Any] | None = None,
) -> list[str]:
    """Gate 5: every figure must be backed by pinned CSV + source SHA-256, with period and status."""
    errors: list[str] = []
    known_values = set()

    for row in metrics:
        mid = row.get("metric_id", "?")
        val = (row.get("value") or "").strip()
        period = (row.get("period") or "").strip()
        status = (row.get("value_status") or "").strip().lower()
        sid = (row.get("source_id") or "").strip()

        src = manifest_by_id.get(sid)
        if mid == "hl_x_headline_register" and not val and not sid and status == "no figures yet":
            continue
        if not src or not re.fullmatch(r"[0-9a-f]{64}", str(src.get("sha256") or "")):
            errors.append(f"Gate 5: metric {mid} lacks a pinned 64-hex SHA-256 source")

        if val:
            known_values.add(val)
            if not period:
                errors.append(f"Gate 5: metric {mid} is missing its period")
            if status not in {"actual", "estimate", "reported status"}:
                errors.append(f"Gate 5: metric {mid} must declare actual, estimate, or reported status")
        else:
            if status not in {"not published", "not available"}:
                errors.append(f"Gate 5: blank metric {mid} must have value_status 'not published' or 'not available'")

    for item in displayed_figures:
        val = (item.get("value") or "").strip()
        if val and val != "Not published by SARS/Treasury" and val not in known_values:
            errors.append(f"Gate 5: displayed figure '{val}' is not backed by pinned data")
        if val and val != "Not published by SARS/Treasury":
            if not (item.get("period") or "").strip():
                errors.append(f"Gate 5: displayed figure '{val}' is missing its period")
            if item.get("is_estimate") and "estimate" not in (item.get("label") or "").lower():
                errors.append(f"Gate 5: estimate figure '{val}' is not labelled as an estimate")

    if fuel_check is not None:
        reported = float(fuel_check.get("reported_total_cl", 0.0))
        annexure = float(fuel_check.get("annexure1_total_cl", 0.0))
        if abs(reported - annexure) > 0.01:
            errors.append("Gate 5: fuel figure does not reconcile with monthly Annexure 1")

    return errors


def gate6_sources_and_paused_outlets(
    urls: Iterable[str],
    *,
    fetcher_targets: Iterable[str] = (),
) -> list[str]:
    """Gate 6: require valid https:// primary URLs and block paused outlet domains."""
    errors: list[str] = []
    for u in urls:
        u_clean = (u or "").strip()
        if not u_clean.startswith("https://"):
            errors.append(f"Gate 6: invalid or missing https source URL: {u_clean}")

    for target in fetcher_targets:
        low = (target or "").lower()
        for domain in PAUSED_OUTLET_DOMAINS:
            if domain in low:
                errors.append(f"Gate 6: fetching paused or excluded outlet domain {domain} is prohibited")
    return errors


def gate7_public_and_secrets(
    text: str,
    *,
    internal_terms: Iterable[str] = (),
) -> list[str]:
    """Gate 7: block internal process dialogue, box paths, internal terms, and secrets."""
    errors: list[str] = []
    if SECRET_PATTERN.search(text or ""):
        errors.append("Gate 7: secret or private key pattern detected")
    if re.search(r'(?:^|[\s"(=])/(?:home|Users|var|opt|tmp|cursor|work' + 'space)/[A-Za-z0-9._-]+', text or ''):
        errors.append("Gate 7: local filesystem path detected in public output")
    internal_phrase_rx = re.compile(r"\b(?:" + "pm" + r"\s+decision|subject\s+to\s+owner\s+override|drafting\s+note|review\s+chatter)\b", re.I)
    if internal_phrase_rx.search(text or ""):
        errors.append("Gate 7: internal process wording detected")
    low = (text or "").lower()
    for term in internal_terms:
        t = term.strip().lower()
        if t and re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", low):
            errors.append("Gate 7: internal term detected in public surface")
    return errors


def handle_x_rate_limit(responses: Iterable[int]) -> dict[str, Any]:
    """Fail-closed X rate-limit handler: wait once on 429, abort on persistent 429 or error."""
    statuses = list(responses)
    if not statuses:
        return {"action": "abort", "publish": False, "reason": "empty response"}
    if statuses[0] == 200:
        return {"action": "continue", "publish": True, "retries": 0}
    if statuses[0] == 429 and len(statuses) >= 2 and statuses[1] == 200:
        return {"action": "continue", "publish": True, "retries": 1}
    return {
        "action": "abort",
        "publish": False,
        "withhold_unchecked_quotes": True,
        "reason": f"HTTP {statuses[-1]}",
    }


def classify_change(
    candidate: dict[str, Any],
    cleared_register: dict[str, Any] | None,
    *,
    timed_out: bool = False,
) -> dict[str, Any]:
    """Classify a candidate update as standard_change or normal_change (fail closed)."""
    if timed_out or cleared_register is None:
        return {
            "change_class": "normal_change",
            "auto_publish": False,
            "reasons": ["classifier unavailable or missing cleared register (fail closed)"],
        }

    reasons: list[str] = []
    cleared_people = {p.lower() for p in cleared_register.get("named_persons", ())}
    cleared_labels = dict(cleared_register.get("case_labels", {}))
    cleared_handles = {h.lstrip("@").lower() for h in cleared_register.get("x_allowlist", ())}
    cleared_defs = dict(cleared_register.get("metric_definitions", {}))

    for person in candidate.get("named_persons", ()):
        if person.lower() not in cleared_people:
            reasons.append("new named natural person")

    for case_id, new_label in candidate.get("case_labels", {}).items():
        old_label = cleared_labels.get(case_id)
        if old_label is not None and old_label != new_label:
            reasons.append(f"label-type change on {case_id}")

    for handle in candidate.get("x_handles", ()):
        if handle.lstrip("@").lower() not in cleared_handles:
            reasons.append(f"unallowlisted X handle @{handle.lstrip('@')}")

    if candidate.get("court_judgment_summary"):
        reasons.append("court-judgment summary")

    if candidate.get("wording_changed"):
        reasons.append("disclaimer, suppression, X display or estimate-label wording changed")

    for mid, new_def in candidate.get("metric_definitions", {}).items():
        old_def = cleared_defs.get(mid)
        if old_def is not None and old_def != new_def:
            reasons.append(f"definition or period changed for {mid}")

    for hl in candidate.get("x_headlines", ()):
        if gate3_neutrality_and_labels(hl) or gate1_privacy(hl, private_names=candidate.get("private_names", ())):
            reasons.append("quoted X headline has restricted framing or private accused person; hold and do not quote")

    for cell in candidate.get("derived_cells", ()):
        if (cell.get("n") is not None and cell["n"] < 10) or (cell.get("dominant_share") is not None and float(cell["dominant_share"]) >= 0.5):
            reasons.append("derived small cell or dominance concern")

    fuel = candidate.get("fuel_check")
    if fuel is not None and abs(float(fuel.get("reported_total_cl", 0)) - float(fuel.get("annexure1_total_cl", 0))) > 0.01:
        reasons.append("fuel figure does not reconcile with Annexure 1")

    if reasons:
        return {"change_class": "normal_change", "auto_publish": False, "reasons": reasons}
    return {"change_class": "standard_change", "auto_publish": True, "reasons": []}


def load_manifest(path: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {row["id"]: row for row in data.get("sources", [])}


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))
