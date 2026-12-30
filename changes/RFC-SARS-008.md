# RFC-SARS-008: Correct enforcement definition and decode release title

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `ed268342ded553ffe14bd7c79f8ae74f62d4a763` on `rfc/sars-002-labels`.
**Sequence:** This change is second in the sequence, after `rfc/sars-002-labels`, which is based on `main`.
**Branch:** `rfc/sars-002-data-text`.

## Purpose

Align the definition of the R22.2 billion enforcement figure with the website wording and store the release title as plain text instead of an HTML entity. All figures remain unchanged.

## Scope

data/metrics.csv, data/sars_releases.csv and tests/test_data_text.py.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `ed268342ded553ffe14bd7c79f8ae74f62d4a763`. Any rollback must never restore deleted or protected X posts.
