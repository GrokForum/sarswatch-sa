# RFC-SARS-001: Build validation and income tax description

**Date:** 29 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `bac52ec09a5995cc1f528e0ddcf3b16bfcc127dc` on branch `rfc/sars-001-core`.

## Purpose and scope

Write builds to a temporary directory and replace the previous output only after all checks pass. Normalise text checked for internal wording, make the change classifier fail closed, validate data columns and all displayed figures, strengthen source and privacy checks, and correct the denominator of the 7.7% personal income tax figure. Add regression tests.

## Unchanged

`main` and the shared privacy block remain unchanged. Website hosting remains disabled.

## Tests

Run the unit tests and the read-only pull-request workflow, and rebuild all ten pages.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`. The previous content is at commit `bac52ec09a5995cc1f528e0ddcf3b16bfcc127dc`. Any rollback must never restore deleted or protected X posts.
