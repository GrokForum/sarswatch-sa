# RFC-SARS-007: Verify recorded and displayed figures against source extracts

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `08c265668a1233bb9787308f333ac1f3574ce41a` on `rfc/sars-002-names`.
**Branch:** `rfc/sars-002-evidence`.

## Purpose

Gate 5 previously checked only that each figure referred to a pinned source. It now reconstructs figures from short extracts of those sources and compares them with the recorded data and generated pages.

## Scope

Add source extracts with source hashes and page or web locations, an offline verification command, and tests. Covers metrics, personal income tax bands, Tax Ombud statistics and media release titles. The generated website is unchanged.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `09a27527b836131ff6fc4bb59881e7deebd28522`. Any rollback must never restore deleted or protected X posts.
