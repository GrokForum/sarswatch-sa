# RFC-SARS-006: Test timeout handling with a valid refresh

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `72f345d74ba6dbbead0b59426f39389ae0c956b9` on `rfc/sars-002-data-text`.
**Branch:** `rfc/sars-002-timeout`.

## Purpose

Test that a numeric refresh that would otherwise publish automatically requires a separate review when the classifier times out.

## Scope

tests/test_gates_and_build.py.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `09a27527b836131ff6fc4bb59881e7deebd28522`. Any rollback must never restore deleted or protected X posts.
