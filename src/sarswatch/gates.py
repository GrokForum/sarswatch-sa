"""Fail-closed validation gates and change classifier for SARS Watch SA."""

from __future__ import annotations

import csv
import datetime
import functools
import html
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote, urlsplit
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


@functools.lru_cache(maxsize=4096)
def _decode_public_text(text: str) -> str:
    value = text or ""
    for _ in range(5):
        decoded = html.unescape(value) if "&" in value else value
        if not decoded.isascii():
            decoded = unicodedata.normalize("NFKC", decoded)
            decoded = "".join(ch for ch in decoded if unicodedata.category(ch) != "Cf")
        if decoded == value:
            break
        value = decoded
    return value


@functools.lru_cache(maxsize=4096)
def normalise_text(text: str) -> str:
    """Decode entities, normalise Unicode, and remove HTML tags and format characters."""
    decoded = _decode_public_text(text)
    stripped = re.sub(r"<[^>]+>", " ", decoded)
    return re.sub(r"\s+", " ", stripped).strip()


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

    decoded_urls = _decode_public_text(text)
    if "%" in decoded_urls:
        for _ in range(3):
            decoded_urls = unquote(decoded_urls)
    private_names = tuple(private_names)
    separated = re.sub(r"[^a-z0-9]+", " ", decoded_urls.casefold()) if private_names else ""
    for name in private_names:
        cleaned = normalise_text(name).lower()
        parts = re.findall(r"[a-z0-9]+", cleaned)
        variants = []
        if len(parts) >= 2:
            variants = [" ".join(parts), parts[0][0] + " " + parts[-1]]
        if cleaned and (
            re.search(r"(?<!\w)" + re.escape(cleaned) + r"(?!\w)", low)
            or any(re.search(r"(?<!\w)" + re.escape(v) + r"(?!\w)", separated) for v in variants)
        ):
            errors.append("Gate 1: private person name detected")

    # Initials followed by a surname identify an individual even without a full name.
    initial_pattern = r"(?<![\w.])(?:[A-Z]\.(?:\s*|-)?(?:[A-Z]\.(?:\s*|-)?)*|[A-Z]\s+)[A-Z][a-z]+(?:[-'][A-Z]?[a-z]+)*\b"
    initial_text = normalise_text(decoded_urls)
    for match in re.finditer(initial_pattern, initial_text):
        # "X" is also the name of the social media platform at the end of a sentence.
        if match.group(0).startswith("X. ") and re.search(r"\b(?:on|from|to|via|about)\s+$", initial_text[:match.start()], re.I):
            continue
        errors.append("Gate 1: initial and surname detected")
        break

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


NUMERIC_COLUMNS = {
    "pit_bands.csv": (
        "individuals_count", "individuals_pct", "taxable_income_bn", "taxable_income_pct",
        "tax_before_relief_bn", "tax_before_relief_pct", "final_tax_payable_bn", "final_tax_payable_pct",
    ),
    "ombud_stats.csv": (
        "contacts", "queries", "formal_complaints", "implementation_rate_pct", "top10_refunds_m",
    ),
    "nugent_tracker.csv": ("rec_number",),
}

MONTH_NAMES = "January|February|March|April|May|June|July|August|September|October|November|December"


def numeric_tokens(text: str) -> list[str]:
    """Return comparable numeric tokens, preserving combined thousands."""
    text = normalise_text(text)
    text = re.sub(r"(?<![A-Za-z0-9])[0-9a-fA-F]{64}(?![A-Za-z0-9])", " ", text)
    text = re.sub(r"\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}(?::\d{2})?(?:[+-]\d{2}:\d{2})?)?", " ", text)
    text = re.sub(r"(?<![0-9])[0-9]{2}:[0-9]{2}(?= SAST)", " ", text)
    pattern = r"\d{1,3}(?:[ ,]\d{3})+(?:\.\d+)?(?!\d)|\d+(?:\.\d+)?"
    return [re.sub(r"[ ,]", "", m.group(0)) for m in re.finditer(pattern, text)]


def supplementary_figures(
    datasets: dict[str, Iterable[dict[str, str]]],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for name, rows in datasets.items():
        for row in rows:
            sid = row.get("source_id", "")
            # Include an item even when every value in the row is blank.
            items.append({"kind": "supplementary", "dataset": name, "source_id": sid, "value": ""})
            for column, value in row.items():
                if column in {"source_id", "date_checked"}:
                    continue
                items.append({
                    "kind": "supplementary",
                    "dataset": name,
                    "source_id": sid,
                    "value": value,
                    "numeric": column in NUMERIC_COLUMNS.get(name, ()),
                    "period": row.get("period") or row.get("fiscal_year") or row.get("date_checked") or "",
                })
    return items


def gate5_no_invented_numbers(
    metrics: Iterable[dict[str, str]],
    manifest_by_id: dict[str, dict[str, Any]],
    *,
    displayed_figures: Iterable[dict[str, Any]] = (),
    fuel_check: dict[str, Any] | None = None,
    source_evidence: dict[str, Any] | None = None,
    evidence_datasets: dict[str, list[dict[str, str]]] | None = None,
) -> list[str]:
    """Gate 5: every figure must be backed by pinned CSV + source SHA-256, with period and status."""
    errors: list[str] = []
    known_values = set()
    seen_ids = set()
    metric_rows = list(metrics)
    metrics = metric_rows

    for row in metrics:
        mid = row.get("metric_id", "?")
        if not mid or mid in seen_ids:
            raise ValueError(f"Gate 5: missing or duplicate metric_id: {mid}")
        seen_ids.add(mid)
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

    displayed = list(displayed_figures)
    supported: set[str] = set()
    for row in metric_rows:
        for column, value in row.items():
            if column not in {"metric_id", "source_id"}:
                supported.update(numeric_tokens(value))
    for item in displayed:
        if item.get("kind") == "supplementary":
            supported.update(numeric_tokens(item.get("value") or ""))
        elif item.get("kind") == "derived":
            supported.update(numeric_tokens(item.get("value") or ""))

    for item in displayed:
        val = (item.get("value") or "").strip()
        if item.get("kind") == "supplementary":
            src = manifest_by_id.get(item.get("source_id", ""))
            if not src or not re.fullmatch(r"[0-9a-f]{64}", str(src.get("sha256") or "")):
                errors.append(f"Gate 5: supplementary figure lacks a pinned source: {item.get('dataset', '')}")
            if val and item.get("numeric") and not re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?", val):
                errors.append(f"Gate 5: invalid numeric value in {item.get('dataset', '')}: {val}")
            if val and not item.get("period"):
                errors.append(f"Gate 5: supplementary figure lacks a period: {item.get('dataset', '')}")
            continue
        if item.get("kind") == "derived":
            continue
        if item.get("kind") == "rendered_number":
            if val not in supported and val not in item.get("allowed_references", ()):
                errors.append(f"Gate 5: displayed number {val} on {item.get('page', '')} is not backed by recorded data")
            continue
        if val and val != "Not published by SARS/Treasury" and val not in known_values:
            errors.append(f"Gate 5: displayed figure '{val}' is not backed by pinned data")
        if val and val != "Not published by SARS/Treasury":
            if not (item.get("period") or "").strip():
                errors.append(f"Gate 5: displayed figure '{val}' is missing its period")
            if item.get("is_estimate") and "estimate" not in (item.get("label") or "").lower():
                errors.append(f"Gate 5: estimate figure '{val}' is not labelled as an estimate")

    if source_evidence is not None:
        from sarswatch.source_evidence import check_source_evidence
        evidence_data = dict(evidence_datasets or {})
        evidence_data["metrics.csv"] = metric_rows
        errors.extend(check_source_evidence(source_evidence, evidence_data, manifest_by_id))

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
    """Require valid https sources and block paused outlet domains on every URL."""
    errors: list[str] = []
    source_urls = list(urls)
    targets = list(fetcher_targets)
    for u in source_urls + targets:
        raw = (u or "").strip()
        try:
            parsed = urlsplit(raw)
            host = (parsed.hostname or "").rstrip(".").lower()
            port = parsed.port
        except ValueError:
            errors.append(f"Gate 6: invalid or missing https source URL: {raw}")
            continue
        if (
            not raw.startswith("https://") or parsed.scheme != "https" or not host
            or parsed.username is not None or parsed.password is not None
            or any(ch.isspace() or ch == chr(92) or ord(ch) < 32 for ch in raw)
            or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host)
            or "." not in host or port == 0
        ):
            errors.append(f"Gate 6: invalid or missing https source URL: {raw}")
        decoded = unquote(raw).lower()
        for domain in sorted(PAUSED_OUTLET_DOMAINS):
            if host == domain or host.endswith("." + domain) or domain in decoded:
                errors.append(f"Gate 6: paused or excluded outlet domain {domain}")
                break
    return errors


GENERIC_INTERNAL_TERMS = (
    "bot account", "automated assistant", "private correspondence",
    "unpublished discussion", "restricted discussion",
)


DEFAULT_INTERNAL_PATTERNS = (
    r"(?<!\w)(?:site|review|assistant|automated|author|coding|repository|lead|sister|watcher)s?[\s_-]+bo[t]s?(?!\w)",
    r"(?<!\w)revi[e]wers?(?:\s+[a-z])?(?!\w)",
    r"(?<!\w)orchestrat(?:or|ors|ion)(?!\w)",
    r"(?<!\w)internal[\s_-]+(?:working[\s_-]+)?(?:notes?|reviews?|comments?|discussions?|use)(?!\w)",
    r"(?<!\w)reviews?[\s_-]+(?:comments?|notes?|feedback|chatter)(?!\w)",
    r"(?<!\w)(?:agents?|assistants?)[\s_-]+(?:instructions?|notes?|prompts?)(?!\w)",
    r"(?<!\w)owner(?:'s)?[\s_-]+(?:overrides?|decisions?|approvals?)(?!\w)",
    r"(?<!\w)(?:approvals?[\s_-]+(?:pending|awaiting)|(?:pending|awaiting)[\s_-]+approval)(?!\w)",
)


def gate7_public_and_secrets(
    text: str,
    *,
    internal_terms: Iterable[str] = (),
) -> list[str]:
    """Gate 7: block internal process dialogue, box paths, internal terms, and secrets."""
    errors: list[str] = []
    norm = normalise_text(text or "")
    decoded = _decode_public_text(text or "")
    joined = normalise_text(re.sub(r"<[^>]+>", "", decoded))
    variants = list(dict.fromkeys((text or "", decoded, norm, joined)))

    def found(pattern: str, flags: int = 0) -> bool:
        return any(re.search(pattern, v, flags) for v in variants)

    if any(SECRET_PATTERN.search(v) for v in variants):
        errors.append("Gate 7: secret or private key pattern detected")
    if found(r'(?:^|[\s"(=>:])/(?:home|Users|var|opt|tmp|cursor|work' + r'space)(?:/[A-Za-z0-9._-]*)?'):
        errors.append("Gate 7: local filesystem path detected in public output")
    if found(r'(?:~' + '/' + r'|\$HOME\b|\$\{HOME\}|file://)'):
        errors.append("Gate 7: local filesystem path detected in public output")
    if found(r"\b(?:" + "pm" + r"\s+decision|subject\s+to\s+owner\s+override|drafting\s+note|review\s+chatter)\b", re.I):
        errors.append("Gate 7: internal process wording detected")
    if found(r"\bask-[a-z0-9]{6}\b", re.I):
        errors.append("Gate 7: request identifier detected in public output")
    if found(r"\bGO\b(?:[\s:_-]+[A-Z][A-Z0-9]*(?:[-_]\d+)*)?", 0):
        # The uppercase approval marker is an internal term in every standalone use.
        errors.append("Gate 7: approval wording detected in public output")
    if found(r"\b(?:(?:wave|phase)[\s_-]*\d+|pilots?)\b", re.I):
        errors.append("Gate 7: internal stage wording detected in public output")
    if found(r"\b(?:RFC|CHG|INC|PRB)-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", re.I):
        errors.append("Gate 7: change identifier detected in public output")
    if any(found(pattern, re.I) for pattern in DEFAULT_INTERNAL_PATTERNS):
        errors.append("Gate 7: internal wording detected in public output")
    low_variants = [v.casefold() for v in variants]
    for term in internal_terms:
        t = normalise_text(term).casefold()
        if t and any(re.search(r"(?<!\w)" + re.escape(t) + r"(?!\w)", v) for v in low_variants):
            errors.append("Gate 7: internal term detected in public surface")
    return list(dict.fromkeys(errors))


def load_private_lists(
    repo_root: Path, path: Path | None, *, required: bool = False
) -> dict[str, tuple[str, ...]]:
    """Load private filtering lists from a JSON file outside the repository."""
    if path is None:
        if required:
            raise ValueError("Private filtering lists are required for this build")
        return {"internal_terms": (), "private_names": ()}
    resolved = path.resolve()
    repo = repo_root.resolve()
    if resolved == repo or repo in resolved.parents:
        raise ValueError("Private filtering lists must be stored outside the repository")
    try:
        text = resolved.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise FileNotFoundError("Private filtering lists are missing") from None
    except (OSError, UnicodeError):
        raise ValueError("Private filtering lists are unreadable") from None
    if not text.strip():
        raise ValueError("Private filtering lists must not be empty")
    data = json.loads(text)
    if not isinstance(data, dict) or set(data) != {"internal_terms", "private_names"}:
        if data == {}:
            raise ValueError("Private filtering lists must not be empty")
        raise ValueError("Private filtering lists have an invalid structure")
    result = {}
    for key in ("internal_terms", "private_names"):
        values = data[key]
        if not isinstance(values, list) or any(
            not isinstance(v, str) or not v.strip() or (not normalise_text(v))
            for v in values
        ):
            raise ValueError("Private filtering lists must contain non-empty strings")
        if not values:
            raise ValueError("Private filtering lists must not be empty")
        result[key] = tuple(values)
    return result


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


REFRESH_FIELDS = frozenset({"value", "period", "definition", "value_status", "source_id", "date_checked"})


def _normal_change(*reasons: str) -> dict[str, Any]:
    return {"change_class": "normal_change", "auto_publish": False, "reasons": list(reasons)}


def classify_change(
    candidate: dict[str, Any],
    cleared_register: dict[str, Any] | None,
    *,
    timed_out: bool = False,
) -> dict[str, Any]:
    """Allow only explicitly approved, same-shape refreshes to publish automatically."""
    if timed_out or not isinstance(cleared_register, dict) or not isinstance(candidate, dict):
        return _normal_change("classifier unavailable or missing cleared register (fail closed)")
    try:
        if set(candidate) != {"refreshes"}:
            return _normal_change("change is not an explicitly approved refresh, or has unknown fields")
        refreshes = candidate["refreshes"]
        allowed = cleared_register.get("refreshable_metrics")
        previous = cleared_register.get("metrics")
        if not isinstance(refreshes, dict) or not refreshes:
            return _normal_change("missing refresh data")
        if not isinstance(allowed, (list, tuple, set, frozenset)) or not isinstance(previous, dict):
            return _normal_change("cleared register does not define approved refreshes")
        reasons = []
        for mid, new in refreshes.items():
            old = previous.get(mid)
            if mid not in allowed or not isinstance(old, dict):
                reasons.append(f"metric {mid} is new or not approved for automatic refresh")
                continue
            if not isinstance(new, dict) or set(new) != REFRESH_FIELDS or set(old) != REFRESH_FIELDS:
                reasons.append(f"metric {mid} has missing, renamed or unknown fields")
                continue
            if any(not isinstance(v, str) for v in list(new.values()) + list(old.values())):
                reasons.append(f"metric {mid} has invalid field types")
                continue
            for field in ("period", "definition", "value_status", "source_id"):
                if new[field] != old[field]:
                    reasons.append(f"metric {mid} changed {field}")
            # Named claims and qualitative statements always require a separate review.
            if old["value_status"] not in {"actual", "estimate"} or not re.fullmatch(
                r"R?-?\d[\d ,]*(?:\.\d+)?(?:%| (?:billion|million|thousand))?", new["value"]
            ) or not re.fullmatch(
                r"R?-?\d[\d ,]*(?:\.\d+)?(?:%| (?:billion|million|thousand))?", old["value"]
            ):
                reasons.append(f"metric {mid} is not a numeric refresh")
            old_date = datetime.date.fromisoformat(old["date_checked"])
            new_date = datetime.date.fromisoformat(new["date_checked"])
            if new_date < old_date:
                reasons.append(f"metric {mid} has an earlier checked date")
            if gate1_privacy(new["value"]) or gate2_taa_confidentiality(text=new["value"]) or gate7_public_and_secrets(new["value"]):
                reasons.append(f"metric {mid} contains restricted content")
        if reasons:
            return _normal_change(*reasons)
        return {"change_class": "standard_change", "auto_publish": True, "reasons": []}
    except (TypeError, ValueError, KeyError, AttributeError):
        return _normal_change("classifier could not read the change (fail closed)")


def load_manifest(path: Path) -> dict[str, dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return {row["id"]: row for row in data.get("sources", [])}


def load_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))
