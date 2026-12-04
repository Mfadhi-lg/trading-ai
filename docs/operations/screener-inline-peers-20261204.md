# Screener inline peer evidence, 4 December 2026

Source correction only; no deployment, production retry, migration or retained-data
rewrite is performed by this change.

The bounded financial attempt retained a successful company page and a rejected
HTTP 405 peer API response. The saved primary contained a real peer table. Its
seventh company row used an explicitly marked `row-group-label` spanning five
custom columns; the old parser counted physical cells and rejected that row.

The peer parser now maps original cells to logical columns. It retains the exact
label text and span as a source cell, creates no metric observations for those
covered custom columns, and keeps the remaining cells aligned to their actual
headers. Only marked labels spanning unknown custom columns are supported;
unmarked spans, recognized-metric spans, rowspans and inconsistent widths reject.
The explicit `Last result date`/`YYYYMM` column is retained as source metadata,
not a financial peer metric. Other unknown metric observations retain the existing
`manual_review` validation; no custom metric definition or acceptance rule changes.

Full company pages select the results table inside `#peers`. For an unlinked
subject row, its matching source-company ID, unique primary identity and explicit
first-party standalone canonical URL can supply the observation's source URL.
The original source cell remains unlinked. Missing/conflicting primary evidence
rejects; no hyperlink or response URL is fabricated.

Both company acquisition entry points use a captured inline peer table without
requesting the peer API. A loading placeholder retains the existing supplemental
request path. Captured invalid tables fail closed. Inline ingestion creates a
separate `screener-peer-table` parser artifact, version `0.10.0`, against the same
original main blob and genuine company-page fetch. It creates no supplemental
HTTP observation. Saved-blob reprocessing understands that same-blob relationship
without issuing requests or inventing API provenance. Legacy XHR fragments remain
supported. The main parser artifact version is also `1.1.4`, so a new peer-provenance graph
cannot replace the supplemental link on a historical `1.1.3` accepted artifact.
Both ingestion and reprocessing require the current peer artifact to pass
validation before linking it, including when the main artifact is already cached.
Failed peer validation preserves the previous supplemental link and acceptance.
Historical parser versions and accepted records are retained.

New synthetic tests cover spans/alignment, metadata, subject provenance, malicious
or mismatched canonical evidence, scoped tables, request suppression/fallback,
retained invalid captures, unknown-metric review, same-fetch/blob persistence and
request-free reprocessing. The persistence test deliberately supplies a synthetic
company parser/validator to isolate peer provenance; it does not certify unrelated
full financial validation. Existing legacy peer parsing/persistence/reprocessing
regressions run separately.

A newly sealed and independently reviewed image/release is required before this
code can change runtime behavior. Existing consumed attempts, retry times, stop
receipts, raw responses and global admission controls are not cleared by it.
