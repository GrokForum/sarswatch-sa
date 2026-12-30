# RFC-SARS-005: Restrict site output to designated directories

**Date:** 30 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `a6779b22219804d4bda0edf5c213378056d0a0c4` on `rfc/sars-002-timeout`.
**Branch:** `rfc/sars-002-output`.

## Purpose

Allow builds only in the repository build directory or the public directory of the site repository. Refuse to replace unrelated files, symbolic links or unrecognised directories, and check the destination again before replacing it.

## Scope

src/sarswatch/build_site.py, tests, README.md and the read-only pull-request workflow, which now builds into the ignored build directory.

## Unchanged

The shared header, footer and privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the repository checks and the read-only pull-request workflow, and compare generated pages with the site repository.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `09a27527b836131ff6fc4bb59881e7deebd28522`. Any rollback must never restore deleted or protected X posts.
