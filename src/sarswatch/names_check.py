"""Check repository files against a private list of blocked names.

The readable list is kept outside public repositories. Only synthetic names are
used in the repository's test fixtures.
"""
from __future__ import annotations

import argparse
import html
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path
from urllib.parse import unquote


def words(text: str) -> list[str]:
    value = text
    for _ in range(5):
        decoded = unquote(html.unescape(value))
        decoded = unicodedata.normalize("NFKC", decoded)
        decoded = "".join(c for c in decoded if unicodedata.category(c) != "Cf")
        if decoded == value:
            break
        value = decoded
    return re.findall(r"[^\W_]+", value.casefold())


def load_blocked_names(path: Path | None, repos: list[Path]) -> tuple[str, ...]:
    if path is None or not str(path).strip():
        raise ValueError("A blocked-names file is required")
    resolved = Path(path).resolve()
    for repo in repos:
        root = Path(repo).resolve()
        if resolved == root or root in resolved.parents:
            raise ValueError("The blocked-names file must be stored outside the repository")
    try:
        lines = resolved.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        raise ValueError("The blocked-names file is missing or unreadable") from None
    terms = tuple(line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#"))
    if not terms:
        raise ValueError("The blocked-names file is empty")
    if any(not words(term) for term in terms):
        raise ValueError("The blocked-names file contains an invalid entry")
    return terms


def find_names(text: str, terms: tuple[str, ...]) -> list[int]:
    variants = [text, re.sub(r"<[^>]+>", " ", text), re.sub(r"<[^>]+>", "", text)]
    hits: set[int] = set()
    for variant in variants:
        normalized = " " + " ".join(words(variant)) + " "
        for index, term in enumerate(terms, start=1):
            needle = " " + " ".join(words(term)) + " "
            if needle in normalized:
                hits.add(index)
    return sorted(hits)


def redact(text: str, terms: tuple[str, ...]) -> str:
    for index, term in enumerate(terms, start=1):
        parts = re.split(r"\s+", term)
        text = re.sub(r"\s+".join(re.escape(p) for p in parts), f"[term #{index}]", text, flags=re.I)
    return text


def git(repo: Path, *args: str) -> bytes:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode:
        raise ValueError("Could not read the repository with git")
    return result.stdout


def scan_repository(repo: Path, terms: tuple[str, ...]) -> tuple[int, list[str]]:
    repo = Path(repo).resolve()
    tracked = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    names = sorted({n.decode("utf-8") for n in tracked.split(b"\0") if n})
    if not names:
        raise ValueError("No repository files to check")
    errors: list[str] = []
    staged = {
        n.decode("utf-8")
        for n in git(repo, "ls-files", "-z", "--cached").split(b"\0") if n
    }
    for name in names:
        label = redact(name, terms)
        if find_names(name, terms):
            errors.append("Blocked name in a file path")
        path = repo / name
        blobs: list[bytes] = []
        if path.is_symlink():
            errors.append(f"{label}: symbolic link")
            continue
        if path.exists():
            try:
                blobs.append(path.read_bytes())
            except OSError:
                errors.append(f"{label}: unreadable file")
                continue
        if name in staged:
            try:
                blobs.append(git(repo, "show", ":" + name))
            except ValueError:
                errors.append(f"{label}: unreadable staged file")
        hits: set[int] = set()
        for blob in blobs:
            try:
                text = blob.decode("utf-8")
            except UnicodeError:
                errors.append(f"{label}: unsupported file")
                continue
            hits.update(find_names(text, terms))
        for hit in sorted(hits):
            errors.append(f"{label}: blocked name #{hit}")
    return len(names), list(dict.fromkeys(errors))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check repository files for blocked names.")
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--blocked-names", type=Path, default=None)
    parser.add_argument("--site-dir", type=Path, default=None)
    parser.add_argument("--checker", type=Path, default=None,
                        help="Run this checker script with the same blocked-names file")
    parser.add_argument("--base", default="origin/main")
    parser.add_argument("--pr-body-file", type=Path, default=None)
    args, extra = parser.parse_known_args(argv)

    source_root = Path(__file__).resolve().parents[2]
    repo = args.repo.resolve()
    path = args.blocked_names
    if path is None and os.environ.get("SARSWATCH_BLOCKED_NAMES"):
        path = Path(os.environ["SARSWATCH_BLOCKED_NAMES"])
    try:
        terms = load_blocked_names(path, [repo, source_root])
        count, errors = scan_repository(repo, terms)
        if args.site_dir is not None:
            if not args.site_dir.is_dir():
                raise ValueError("Site directory is missing")
            for file in sorted(args.site_dir.rglob("*")):
                if file.is_symlink():
                    errors.append("Site contains a symbolic link")
                elif file.is_file():
                    rel = file.relative_to(args.site_dir).as_posix()
                    try:
                        text = file.read_text(encoding="utf-8")
                    except (OSError, UnicodeError):
                        errors.append(f"Site file {redact(rel, terms)} is unreadable")
                        continue
                    for hit in find_names(rel + "\n" + text, terms):
                        errors.append(f"Site file {redact(rel, terms)}: blocked name #{hit}")
        if args.pr_body_file is not None:
            try:
                body = args.pr_body_file.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                raise ValueError("Pull-request description is unreadable") from None
            if find_names(body, terms):
                errors.append("Pull-request description contains a blocked name")
        if errors:
            for error in errors:
                print(error, file=sys.stderr)
            return 1
        print(f"Blocked-names check passed: {count} repository files checked.")
        if args.checker is not None:
            command = [
                sys.executable, str(args.checker), "--repo", str(repo),
                "--base", args.base, "--head", "HEAD", "--scan-tree",
                "--names-file", str(Path(path).resolve()),
            ]
            if args.site_dir is not None:
                command += ["--site-dir", str(args.site_dir)]
            if args.pr_body_file is not None:
                command += ["--pr-body-file", str(args.pr_body_file)]
            command += extra
            result = subprocess.run(command, capture_output=True, text=True)
            output = result.stdout + result.stderr
            print(redact(output, terms), end="")
            if result.returncode:
                return result.returncode
            if not re.search(r"(?m)^\[PASS\] names \(0 finding\(s\)\)", output):
                print("The checker names check did not pass.", file=sys.stderr)
                return 1
        elif extra:
            parser.error("additional arguments require --checker")
        return 0
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
