# RFC-SARS-004: Add blocked-names checks for repositories and site builds

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `2480786d59a918af07b8fb491c2ffef99bffebc0` on `rfc/sars-002-private-lists`.
**Branch:** `rfc/sars-002-names`.

## Purpose

Check all repository data and files against a blocked-names list stored outside public repositories. Pass the same list to the review checks and optionally to the site builder. The pull-request workflow uses a synthetic fixture.

## Scope

src/sarswatch/names_check.py, src/sarswatch/build_site.py, tests, README.md and the read-only pull-request workflow.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `09a27527b836131ff6fc4bb59881e7deebd28522`. Any rollback must never restore deleted or protected X posts.
