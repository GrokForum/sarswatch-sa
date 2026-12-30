"""Verify recorded figures against short extracts from pinned sources."""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import re
import subprocess
import unicodedata
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

KEYS = {
    "metrics.csv": "metric_id",
    "pit_bands.csv": "taxable_bracket",
    "ombud_stats.csv": "fiscal_year",
}
FIELDS = {
    "metrics.csv": ("value",),
    "pit_bands.csv": (
        "individuals_count", "individuals_pct", "taxable_income_bn", "taxable_income_pct",
        "tax_before_relief_bn", "tax_before_relief_pct", "final_tax_payable_bn", "final_tax_payable_pct",
    ),
    "ombud_stats.csv": (
        "contacts", "queries", "formal_complaints", "implementation_rate_pct",
        "top10_refunds_m", "systemic_investigations",
    ),
}
EVIDENCE_FILE = Path("source-extracts") / "figures.json"


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", html.unescape(text))).strip()


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record_id(dataset: str, key: str, field: str) -> str:
    return dataset + "|" + key + "|" + field


def expected_ids(datasets: dict[str, list[dict[str, str]]]) -> dict[str, tuple[dict[str, str], str]]:
    result = {}
    for dataset, rows in datasets.items():
        if dataset not in KEYS:
            raise ValueError(f"Gate 5: unexpected evidence dataset {dataset}")
        seen = set()
        for row in rows:
            key = row.get(KEYS[dataset], "")
            if not key or key in seen:
                raise ValueError(f"Gate 5: missing or duplicate row in {dataset}")
            seen.add(key)
            for field in FIELDS[dataset]:
                result[record_id(dataset, key, field)] = (row, field)
    return result


def _number(text: str) -> Decimal:
    cleaned = re.sub(r"[ ,]", "", text)
    value = Decimal(cleaned)
    if not value.is_finite():
        raise ValueError("non-finite number")
    return value


def _capture(capture: dict[str, Any], extracts: dict[str, Any], used: list[str]) -> str:
    eid = capture["extract"]
    extract = extracts[eid]
    used.append(eid)
    pattern = capture["match"]
    if pattern.count("[[v]]") != 1:
        raise ValueError("invalid capture pattern")
    before, after = pattern.split("[[v]]")
    body = r"(.+?)" if capture.get("text") else r"(-?\d[\d ,]*(?:\.\d+)?)"
    regex = re.escape(before) + body + re.escape(after)
    matches = list(re.finditer(regex, extract["text"]))
    if len(matches) != 1:
        raise ValueError(f"capture does not occur exactly once in extract {eid}")
    value = matches[0].group(1).strip()
    if not capture.get("text"):
        # Reject a capture that stops in the middle of a longer number.
        m = matches[0]
        start, end = m.span(1)
        text = extract["text"]
        if (start > 0 and (text[start - 1].isdigit() or text[start - 1] == ".")) or (
            end < len(text) and (text[end].isdigit() or (
                text[end] == "." and end + 1 < len(text) and text[end + 1].isdigit()))
        ):
            raise ValueError(f"capture splits a number in extract {eid}")
    return value


def _expression(expr: dict[str, Any], extracts: dict[str, Any], used: list[str]) -> str:
    if "match" in expr:
        return _capture(expr, extracts, used)
    op = expr["op"]
    args = [_expression(a, extracts, used) for a in expr.get("args", [])]
    if op == "sum":
        if not args:
            raise ValueError("empty sum")
        value = sum((_number(a) for a in args), Decimal(0))
    elif op == "percent":
        denominator = [_number(_expression(a, extracts, used)) for a in expr["denominator"]]
        if not args or not denominator:
            raise ValueError("empty percentage")
        value = sum((_number(a) for a in args), Decimal(0)) * 100 / sum(denominator, Decimal(0))
    elif op == "count":
        eid = expr["extract"]
        used.append(eid)
        lines = [line for line in extracts[eid]["text"].splitlines() if line.strip()]
        if len(lines) != len(set(lines)):
            raise ValueError("duplicate entries in counted extract")
        value = Decimal(len(lines))
    elif op == "dash_zero":
        if len(args) != 1 or args[0] not in {"–", "-"}:
            raise ValueError("expected a dash in the source table")
        value = Decimal(0)
    elif op == "translate":
        if len(args) != 1 or args[0] not in expr["map"]:
            raise ValueError("source wording does not match the expected wording")
        return expr["map"][args[0]]
    else:
        raise ValueError(f"unknown operation {op}")
    return format(value, "f")


def _format(value: str, style: str) -> str:
    if style == "text":
        return value
    if style == "source":
        # Preserve the source's decimal places while normalising thousands separators.
        cleaned = re.sub(r"[ ,]", "", value)
        _number(cleaned)
        return cleaned
    number = _number(value)
    if style == "integer":
        if number != number.to_integral_value():
            raise ValueError("expected an integer")
        return str(int(number))
    if style == "group":
        whole, dot, fraction = format(number, "f").partition(".")
        return f"{int(whole):,}".replace(",", " ") + (dot + fraction if dot else "")
    if style == "decimal1":
        return str(number.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
    raise ValueError(f"unknown format {style}")


def load_evidence(repo_root: Path) -> dict[str, Any]:
    path = Path(repo_root) / EVIDENCE_FILE
    if path.is_symlink():
        raise ValueError("Gate 5: source extracts must not be a symbolic link")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("Gate 5: source extracts are missing or unreadable") from None
    if not isinstance(data, dict) or set(data) != {"extracts", "records"}:
        raise ValueError("Gate 5: source extracts have an invalid structure")
    return data


def check_source_evidence(
    evidence: dict[str, Any],
    datasets: dict[str, list[dict[str, str]]],
    manifest: dict[str, dict[str, Any]],
) -> list[str]:
    errors: list[str] = []
    try:
        extracts = evidence["extracts"]
        records = evidence["records"]
        if not isinstance(extracts, dict) or not isinstance(records, dict) or not extracts:
            raise ValueError("invalid structure")
        for eid, extract in extracts.items():
            if set(extract) != {"source_id", "source_sha256", "page", "location", "text", "sha256"}:
                errors.append(f"Gate 5: extract {eid} has unknown or missing fields")
                continue
            source = manifest.get(extract["source_id"])
            if not source or extract["source_sha256"] != source.get("sha256"):
                errors.append(f"Gate 5: extract {eid} does not match its pinned source")
            if not isinstance(extract["text"], str) or not extract["text"].strip():
                errors.append(f"Gate 5: extract {eid} is empty")
            elif digest(extract["text"]) != extract["sha256"]:
                errors.append(f"Gate 5: extract {eid} has changed")
            page = extract["page"]
            if not extract["location"] or (page is not None and (type(page) is not int or page < 1)):
                errors.append(f"Gate 5: extract {eid} has no valid location")
        if errors:
            return errors

        expected = expected_ids(datasets)
        for rid in sorted(set(records) - set(expected)):
            errors.append(f"Gate 5: source evidence refers to an unknown figure: {rid}")
        for rid, (row, field) in expected.items():
            record = records.get(rid)
            if record is None:
                errors.append(f"Gate 5: no source evidence for {rid}")
                continue
            try:
                value = row.get(field, "")
                if record.get("blank") is True:
                    if set(record) != {"blank"} or value != "":
                        raise ValueError("a value recorded as blank now contains a figure")
                    continue
                if set(record) - {"additional_sources"} != {"template", "values"}:
                    raise ValueError("invalid evidence record")
                used: list[str] = []
                rendered_values = {}
                for name, spec in record["values"].items():
                    captured = _expression(spec["from"], extracts, used)
                    rendered_values[name] = _format(captured, spec.get("format", "text"))
                if not used:
                    raise ValueError("no source extract referenced")
                allowed_sources = {row.get("source_id", "")}
                allowed_sources.update(record.get("additional_sources", []))
                for eid in used:
                    if extracts[eid]["source_id"] not in allowed_sources:
                        raise ValueError("evidence comes from a different source")
                rebuilt = record["template"].format(**rendered_values)
                if value != rebuilt:
                    raise ValueError("recorded value does not match the source extract")
            except (KeyError, TypeError, ValueError, InvalidOperation, ArithmeticError) as exc:
                errors.append(f"Gate 5: {rid}: {exc}")
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        errors.append(f"Gate 5: invalid source evidence: {exc}")
    return errors


class _Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag in {"script", "style"}:
            self.skip += 1
        if tag in {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "td", "th"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self.skip:
            self.skip -= 1

    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)


def verify_snapshots(repo_root: Path, folder: Path) -> list[str]:
    """Compare stored extracts with original source snapshots kept outside the repository."""
    evidence = load_evidence(repo_root)
    manifest = {
        s["id"]: s for s in json.loads(
            (Path(repo_root) / "data/sources_manifest.json").read_text(encoding="utf-8")
        )["sources"]
    }
    errors: list[str] = []
    cache: dict[str, list[str]] = {}
    for eid, extract in evidence["extracts"].items():
        sid = extract["source_id"]
        try:
            if sid not in cache:
                candidates = [p for p in Path(folder).iterdir() if p.is_file() and p.stem == sid]
                if len(candidates) != 1:
                    raise ValueError(f"expected one snapshot for {sid}")
                blob = candidates[0].read_bytes()
                source = manifest[sid]
                if hashlib.sha256(blob).hexdigest() != source["sha256"] or len(blob) != source["bytes"]:
                    raise ValueError(f"snapshot for {sid} does not match its pinned hash")
                if blob.startswith(b"%PDF"):
                    text = subprocess.run(
                        ["pdftotext", "-layout", str(candidates[0]), "-"],
                        check=True, capture_output=True,
                    ).stdout.decode("utf-8")
                    cache[sid] = text.split("\f")
                else:
                    parser = _Text()
                    parser.feed(blob.decode("utf-8"))
                    cache[sid] = ["".join(parser.parts)]
            pages = cache[sid]
            page = extract["page"]
            text = pages[page - 1] if page is not None else "\n".join(pages)
            if normalise(extract["text"]) not in normalise(text):
                # Listing extracts use one line per release; compare each line in order.
                lines = [normalise(line) for line in extract["text"].splitlines() if line.strip()]
                haystack = normalise(text)
                position = 0
                for line in lines:
                    found = haystack.find(line, position)
                    if found < 0:
                        raise ValueError("text not found in the recorded snapshot location")
                    position = found + len(line)
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
            errors.append(f"{eid}: {exc}")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify stored extracts against original source snapshots.")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--snapshots", type=Path, required=True)
    args = parser.parse_args()
    errors = verify_snapshots(args.repo, args.snapshots)
    for error in errors:
        print(error)
    if errors:
        return 1
    print("All stored extracts match the pinned source snapshots.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
