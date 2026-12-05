# WoS Plain Text export

The reusable WoS browser operations query and export from the saved Web of
Science Access Service and its Core Collection page. They use the caller's
explicit query, captured access, cancellation signal and workflow identity.
The retained Page loan, Document checks and export resources settle inside the
same operation scope. The export field list is fixed.
Query can open the saved Direct entry on a fresh page before loading Advanced
Search. CARSI uses its current institution route and may request sign-in or
verification in Browser.

Research Search groups the caller's native expression and intersects it with
the effective journal ISSNs using `IS`. It verifies that the returned ISSNs
match the captured scope before delivering evidence. A date range uses two
calendar days in the native `DOP` field. WoS can include records with incomplete
date precision. Formal and early-access dates remain separate in export
evidence. [Clarivate Core Collection field tags](https://webofscience.zendesk.com/hc/en-us/articles/26916347018257-Web-of-Science-Core-Collection-Advanced-Search-Field-Tags)

The visible `Your search found no results` alert on the Core Collection
advanced search form completes the query with zero records and skips export.
When that alert remains on a retained page, the next query reloads the search
form before submitting its query.

The export fields are fixed:

| Group | Selected fields |
| --- | --- |
| Author, Title, Source | Author(s), Title, Source, ISSN, PubMed ID |
| Abstract, Keyword, Addresses | Abstract, Document Type, Keywords |
| Cited References and Use | None |
| Funding and Other | None |

The native operation reads each leaf checkbox's `checked` state and changes
only mismatches. It saves, reopens Edit, and checks all leaf choices before
returning to the export dialog. A displayed count of eight is insufficient.
Missing, duplicated, disabled or unverifiable controls fail explicitly; there
is no fallback to another content preset. Group checkboxes are not leaf fields.

The task rechecks the current content, record range, Core Collection route and
captured page/document before exporting. The per-batch limit comes from the
current ending-range control's accessible description. The input's `max`
attribute is not a substitute, and an unknown limit is an error. The download
still requires the native event on the bound page, its observed URL chain and
the server-issued staging path; cancellation and document replacement retain
their existing refusal behavior. Results capture a lightweight native Document
binding; polling uses the bounded access probe rather than HTML. Export shares
one absolute request deadline across dialogs, verification and download polling.
The known `(overlay:export/exp)` URL transition can refresh the binding only when
Page/process/frame/Document ID and the exact summary route/query remain the same.
Changing result sets or replacing the Document still fails; Export is dispatched
once. Native save and URL attribution remain tied to that original Document.
Cancellation/expiry cancels the original DownloadItem and awaits its actual
terminal before releasing ownership; cleanup remains scoped to the captured
Document. Native success requires the completed item, original attribution and
the necessary post-download checks. Once confirmed, elapsed time during cleanup
cannot change the result to a timeout. Cleanup still settles before returning,
and actual cleanup errors retain their existing handling.

WoS registers its attempt with the [shared Session download router](browser-session.md)
before the action. The original item receives the already-issued staging path inside the
synchronous event callback. Native source/frame and initiator facts precede WoS's
business URL-chain validation. A missing frame or ambiguous source is refused,
and a dispatched attempt without an item makes that physical source unsafe for
new attempts until its actual destruction. Operation cleanup invalidates and
closes the retained source; a subsequent explicit retry needs a fresh page.
Successful item completion and verified pre-click DOM refusals leave the source
reusable for consecutive exports or retries.
The Session entry remains installed for independent work after export cleanup.

## Selector evidence

On 2026-11-07, a task-isolated, normally authenticated Core Collection journal
query reached 15 results. Live DOM inspection confirmed this path:

```text
#export-trigger-btn → #exportToFieldTaggedButton
app-export-out-details → wos-select button[role=combobox]
#option-customFieldSelection → button.custom-field-selection (Edit)
app-custom-field-selection-dialog → Save selections
```

The custom component used `display: contents`; visibility is checked through
its enclosing modal rather than requiring a box on that component. Checkbox
IDs were generated; leaf `aria-label` values were stable within the observed
session. The selected values were `authorTitleSource_AUTHORS`,
`authorTitleSource_TITLE`, `authorTitleSource_SOURCE`, `authorTitleSource_ISSN`,
`authorTitleSource_PMID`, `abstractKeywordAddress_ABSTRACT`,
`abstractKeywordAddress_DOCTYPE` and `abstractKeywordAddress_KEYWORDS`.
Twenty other leaf controls were checked as unselected. Clicking Edit selected
Custom and opened its editor; Save returned to Plain Text. The ending-range
description specified 1,000 records per export, with no `max` attribute.
This observation is not a universal batch-size guarantee.

Saving and reopening retained the exact eight fields, including after an
export. Reopening the main export dialog reset its preset and range, so each
batch must reestablish them. A two-record Plain Text export contained two
closed records and a terminal `EF`, with the selected fields and automatically
included identifiers/date tags. The original export remains private; tests
use synthetic controls and records. The observation documents that export session.

The adapter delivers each verified batch before requesting the next range. The
default follows the matched count of the bound results page. A caller limit
shortens the final requested range and counts raw rows, including duplicates
and invalid or out-of-scope records. A structurally malformed export contributes
only the count of recognizable closed rows and ends retrieval with a failure.
WoS accessions use the `WOS:` prefix followed by digits or a 15-character mix
of ASCII letters and digits. Normalization uppercases the identifier and
preserves leading zeros. A valid DOI or PMID can identify a record whose `UT`
is missing or invalid. A record with no reliable direct identifier contributes
only to the raw count. Duplicate accessions and incomplete bibliography are
reported with the result.
The Repository checks conflicting identities across the streamed batches. The
query adapter supplies evidence and performs no Repository admission.

WF04 keeps the access target in the same physical page ledger as other tasks.
Query transfers/pins the exact results Document for its captured workflow/task
through consecutive Export operations. The Python finalizer releases that loan
only after native operations and actual item terminals settle; stale releases
cannot free a new workflow. Idle prepared contexts remain bounded and can be
evicted, with exact Page-close feedback invalidating Login state. Original source
pages keep occupying capacity until `DownloadItem.done`; the Runtime form-POST
capability limit does not change the existing WoS production export route. See
[page resources](browser-pages.md) and [native Session evidence](browser-session.md).
