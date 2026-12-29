# RFC-SARS-001: Error page, licensing information and page checks

**Date:** 29 December 2026 (Africa/Johannesburg).
**Environment:** DEV.
**Previous commit:** `c7b28ccd0864b68b02782fc87b5790fd37037167` on branch `rfc/sars-001-core`.

## Purpose

Give readers a consistent page when an address does not exist, show when source data was last retrieved, document licensing options and describe X account selection accurately.

## Scope

- Generate `404.html` with the shared header and footer, draft notice, noindex and counter, and show the latest source retrieval time in SAST on every page.
- Check the shared page elements and every stored data field during the build; preserve the previous output when these checks fail and protect repository files from being used as output.
- Add `COMMERCIAL.md` describing separate licensing for closed or proprietary use.
- Describe X accounts as allowlisted, identity-checked accounts and use the `x_allowlist.csv` column `identity_checked_date`.
- Link the Headlines page to MediaWatch SA.
- Add tests for these page elements, data checks, sister-site links and repeatable builds.

## Unchanged

`main`, the shared privacy block, the pinned source data and the shared four-part footer remain unchanged. Website hosting remains disabled and no custom domain is attached.

## Tests

Run the unit and adversarial tests and build the static site. Expect ten HTML pages, including `404.html`.

## Rollback

Make a forward revert commit through a pull request, preserving `changes/`, and rerun the checks. The previous content is available at commit `c7b28ccd0864b68b02782fc87b5790fd37037167`. Any rollback must never restore deleted or protected X posts.
