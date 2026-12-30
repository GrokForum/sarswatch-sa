# RFC-SARS-002: Clarify VAT and personal income tax labels

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `09a27527b836131ff6fc4bb59881e7deebd28522` on `main`.
**Branch:** `rfc/sars-002-labels`.

## Purpose

Identify R604.0 billion as total domestic VAT. Describe the personal income tax shares as shares of the 8 337 861 registered individuals above the tax threshold in Budget Review 2026, Table 4.5. All figures remain unchanged.

## Scope

data/metrics.csv, src/sarswatch/build_site.py and tests.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `09a27527b836131ff6fc4bb59881e7deebd28522`. Any rollback must never restore deleted or protected X posts.
