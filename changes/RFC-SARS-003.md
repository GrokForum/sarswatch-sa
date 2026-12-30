# RFC-SARS-003: Require private filtering lists for standard builds

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `32fa04224bc6203fbff266f59da26c7cd90b72f8` on `rfc/sars-002-output`.
**Branch:** `rfc/sars-002-private-lists`.

## Purpose

Require non-empty private filtering lists by default, add an explicit development mode for local previews, and restore default detection of internal wording with generic patterns. Run the pull-request workflow with a synthetic fixture.

## Scope

src/sarswatch/, tests, README.md and the read-only pull-request workflow.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `09a27527b836131ff6fc4bb59881e7deebd28522`. Any rollback must never restore deleted or protected X posts.
