# ACQ-CORE-FUNCTIONALITY-01

## Retained financial evidence

Fetches 93589–93591 were exported with the existing read-only PostgreSQL role.
The three original SHA-256 and size checks passed against `response_blobs`.
Replaying the original company bytes with peer parser 0.10.0 reproduced parse
39366's 149 cells, 115 observations and 20 untyped populated cells. The
[fixture provenance](../../scrapper/tests/fixtures/screener/simca_93589/provenance.json)
lists all 20 zero-based source coordinates, exact header and cell whitespace,
display strings, and missing classifications. The 20 cells carry values, so
their missing classification is null. Other cells carry source blanks or
dashes. The original company capture included scripts, an account-menu entry
and CSRF fields. Those were removed from the repository fixture. The peer
table and both supplemental bodies were verified unchanged by sanitization.

The new peer headers encode their tooltips in nested tags. This previously
left all nine core headers and the date header unknown. Source date cells
such as `Sep-26` now remain metadata. Core metrics use full-cell decimal
parsing, including valid Indian and Western grouping and percent formatting.
Industry observations retain raw text, links, coordinates and missing
classifications, with no canonical metric, unit, scale or decimal. Both
validation paths report their labels. The main manifest accepts the one inline
peer table through the existing supplemental validation gate. Parser versions
1.1.5 and 0.11.0 and manifest 1.4.2 namespace the change.

FIVESTAR fetch 93588 has an unrelated NBFC custom layout, plus a marked
five-column group spanning three rows. The parser preserves the group label
once and keeps recognized values aligned. GOLDIAM fetch 93587 provides a
retained negative case. The capture has a standalone marker contract and a
consolidated canonical, which fails the inline identity check.

On 5 December, the authorized SIMCA canary saved three HTTP 200 responses
as fetches 93607–93609. The primary page omitted the leading ordinal
column, moving the company identity to column 0 and the marked five-column
group to column 1. Parser 0.11.0 rejected that group because it assumed two
leading identity columns. The new parser uses the marked inline header
layout to locate identity, and still refuses any grouped span through a
recognized financial column or date metadata. Parser versions 1.1.6 and
0.11.1 preserve separate historical parse identities. The
[second fixture](../../scrapper/tests/fixtures/screener/simca_93607/provenance.json)
retains the source layout and both supplemental bodies. The queue's observed
attempt 4 remained retryable with next eligibility 5 December 2026 at
12:08:19 UTC (17:38:19 IST).

## BSE document canary proposal

Legacy `scrapper/documents/downloader.py` at `90a6a10ab^` used Requests
redirect following. The current downloader follows hops it validates itself.
The retained 149468 canary admitted one transport request and zero redirects.
The source returned 302 before any PDF bytes were retrieved.
[Retained response headers](../../scrapper/tests/fixtures/documents/bse_149468_redirect.json)

Use a new version-2 finite download campaign for CANFINHOME job 149468,
artifact 87061, company 100, period 2026-09-30 and the exact URL in the 302
fixture. Set the one job's `redirect_destination` to the retained Location.
Only the exact same-filename HTTPS BSE archive target is permitted. Authorize
at most two GETs, one redirect, one job, 10 MiB, a 120-second transport window
and the existing 495-second host watchdog. The host reserves two daily
request units, uses the current owner gate and declines the run when fewer
than 495 seconds remain in the approved window. Keep the existing budget
valuation for bytes. There is no companion processing or automatic retry.

Before writing the fresh grant, read the exact queue row under the established
read-only role. Record `attempt_count` and `next_attempt_at_utc` from that row
in the grant, along with a unique campaign ID, the candidate digest and seal,
an explicit authorization reference, and fresh aware `starts_at_utc` and
`expires_at_utc` values. The retained queue showed attempt 1 and a
2026-12-04 11:40:39 UTC eligibility timestamp. The fresh row governs. Require
`RETRYABLE_FAILURE`, no active lease, no existing content, and unchanged
job, artifact, company, host, path, filename and period. Use the existing
`phase4_schedule.execute_once('DOCUMENT_DOWNLOAD', out, recovery_campaign=...)`
route after a separately approved scoped stop exception. Preserve the
download stop and BSE API access holds.

Count success from the new persisted queue attempt and the exact artifact
content. Check `SUCCEEDED`, HTTP 200, one 302 hop to the approved target,
validated PDF media, size within the grant, and SHA-256 equality among
download attempt, content, blob and reread stored bytes. Observe the existing
DOCUMENT_PROCESSING lane complete that same content ID with a persisted
successful extraction. Request separate selected processing approval if the
routine lane cannot process the new ID within the acceptance window.

## Release and separate grants

Three current monitor files differ from their full release-manifest entries
and native operator hashes. The scheduler's runtime subset excludes them.
Native configuration verification fails, including the check used by BSE and
CAP. The sealed original bytes for all three files match Git object
`0e284c599`. The older 21 November release passed the full manifest and native
inventory verification. Activating a prior sealed release still requires an
image, controls and ownership preflight. The active release was left intact.

1. Authorize deployment only after binding the reviewed revision, candidate
   image and manifest hashes, a verified rollback image and manifest, an
   explicit UTC/IST window and the chosen handling of the known monitor drift.
   If restoring the three original sealed operator files as part of deployment,
   authorize that exact restoration before the pointer switch. Preserve the
   existing lane controls, original receipts and lock inodes.
2. Separately authorize one financial canary for SIMCA queue item 18542,
   standalone 2026-09, four transport requests maximum, zero redirects,
   zero retries, current release and fresh window. Refresh queue state and
   honor its current retry time. The last retained attempt was number 3,
   with next eligibility 2026-12-04 16:51:58.690034 UTC. Preserve its stop
   and require the selected persisted acceptance, result rows and provenance.
3. Separately authorize the bounded CANFINHOME canary described above after
   deployment and queue preflight. Resolve only the affected lane stop after
   the selected data outcome is durably verified and the owner authorizes
   that stop resolution. Recheck BSE, CAP, DOCUMENT_DISCOVERY and
   DOCUMENT_PROCESSING following deployment.

## NSE

The retained diagnostic recorded 301 from the exact `www.nseindia.com`
Integrated Filing Financials API to the same path on `www.nseindia.in`.
NSE's public Integrated Filing page on the old hostname also redirects to
the matching official page on the new hostname. The public page confirms the
filing and CSV surface. The exact redirected CSV response could not be
verified through the public web reader. NSE stays outside this repair.
[NSE Integrated Filing](https://www.nseindia.com/companies-listing/corporate-integrated-filing)
