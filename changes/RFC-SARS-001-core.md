# RFC-SARS-001: Core tax-base data, validation gates and static site generator

**Date:** 29 December 2026 (Africa/Johannesburg).

## Purpose

Add the pinned public aggregate data files, fail-closed validation gates, change classifier, static HTML generator, and adversarial test suite for SARS Watch SA.

## Files added or updated

- `data/sources_manifest.json` — 12 pinned official primary sources with HTTP status, retrieval timestamp (SAST), and SHA-256 hash.
- `data/metrics.csv` — 28 public aggregate indicators across tax base, enforcement, official media releases, and governance, with unpublished breakdowns explicitly blank.
- `data/pit_bands.csv` — National Treasury Budget Review 2026 Chapter 4 Table 4.5 income brackets (2026/27 estimate).
- `data/sars_releases.csv` — 55 official SARS media releases categorised from the primary SARS listing.
- `data/ombud_stats.csv` — Office of the Tax Ombud 2025/26 and 2024/25 reported annual figures.
- `data/nugent_tracker.csv` — 27 Nugent Commission recommendations tracked with Commission finding labels and unknown status where no item-level public source is verified.
- `data/x_allowlist.csv` — 15 verified active official and media-outlet X accounts (Fin24 and News24 excluded).
- `templates/watch-privacy-shared-pre-go.html` — pinned shared Watch network privacy notice block.
- `src/sarswatch/gates.py` — seven fail-closed validation gates, Standard vs Normal Change classifier, and X rate-limit handler.
- `src/sarswatch/build_site.py` — deterministic static HTML generator enforcing the Watch network header, footer, noindex, DRAFT banner, GoatCounter pixel, CSP, and shared privacy block.
- `tests/test_gates_and_build.py` — 30 unit and adversarial tests covering all seven gates, the classifier, and full site build compliance.
- `.github/workflows/pr-check.yml` — runs the full test suite and site build from a clean checkout (read-only, no deploy, no artifacts).
- `.gitignore`, `STATUS.md` and `README.md` — updated to document the generator and test command.

## What stays unchanged

- `main` is unchanged; work is on branch `rfc/sars-001-core`.
- No individual taxpayer records, private X post registers, or scheduled collection workflows are included.
- Fuel tax breakdowns remain on PublicFunds and are linked out rather than duplicated.
- GitHub Pages remains off and no custom domain is attached.

## Rollback

Revert the merge commit on `main` with a forward commit through a pull request, preserving `changes/`. Any rollback must never restore deleted or protected X posts.
