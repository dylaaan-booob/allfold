# Shared Browser Session

BrowserRuntime opens the stable `allfold-browser-session` directory under
Electron's `sessionData` using `session.fromPath()`. School sign-in, CARSI,
publishers and business pages share it. Chromium controls cookie, storage and
cache expiry. The application admits one process per profile and lets Electron
close the Session at exit. Page handles, tasks, navigation and authentication
transactions live for the current process. [Electron Session API](https://www.electronjs.org/docs/latest/api/session)

**Browser Session Reset** reserves Browser admission, cancels affected work and
waits for owned page, Solver and DownloadItem cleanup before clearing site
storage, cache and HTTP authentication with the native Session APIs. Its fixed
target is the Browser Session. Workspace files, business SQLite and the
credential store have their own controls. The live runtime can accept new
Browser work after reset settlement.

Reset cancels the current Run if it selected native WoS and waits for its
export and page loan to settle before clearing the Session. A running API-only
Run can continue, and a new Run can start after Reset completes.
When a WoS page loan survives its last request at disconnect, Python holds its
original owner until the existing native drain confirmation. Main closes the
Browser and waits for native operations before sending that confirmation.

One `SharedSessionEvents` lifetime installs the native request/header/redirect/error,
completion and `will-download` listeners. BrowserRuntime and Browser identity
subscribe to that entry; WoS registers an attempt before its export action.
Finishing a task disposes its registrations, never the Session listeners.
Shutdown drains owned work, pages and native items before disposing the entry.

Public reusable-PDF and qualified original-response Download consume this Session
through the shared body owner; see [body downloads](body-downloads.md), including
the accepted native cancellation limitation. The Session-level capabilities below
remain mechanism evidence; production body composition is tested separately.

Request handlers run synchronously in registration order. Each sees the headers
already composed by the preceding handler and returns the next header state.
The entry strips private markers last and calls Electron's callback exactly once.
A throwing or asynchronous handler cancels that request rather than retaining
its callback. Session identity supplies the existing HTTPS UA/Client Hints and
synchronous frame preload. Chromium continues to own cookies and authentication.
The unused Translator/item-saver Cookie/CDP adapter and its token/merge tests are
removed; no Cookie export, manual login synchronization or cross-origin
Authorization forwarding replaces it.

BrowserRuntime records workflow/task/request/attempt and Page/native-frame facts
when a real native request begins; a known preload Document ID is included when
available. Absence remains absence. Host fetches use `sessionEvents.fetch` with
an explicit owner, attempt, parent deadline, signal and authority validator.
Covers is one host-fetch consumer and keeps
`credentials: 'omit'`. A random marker associates a fetch with Chromium's request
ID at `onBeforeSendHeaders`, then is removed before consumers or the network see
it. Redirects retain that native request association. Returned request facts
contain actual observed redirect/response URLs and status, never `Response.url`
or a private Electron Response field. Terminal native events remove request-ID
references; cancellation and failed dispatch remove unused marker registrations.
No URL, selected tab, Service label or request ordering supplies ownership.

Cover's origin cooldown uses the parent deadline and cancellation signal. After
cooldown, Main rechecks both before sending the request. The request and its
response read have up to 20 seconds from dispatch, capped by the remaining parent
deadline. Retries and recovery continue under the original parent deadline.
See [task budgets](collection-runtime.md#queueing-and-execution-deadlines).

Ordinary body streams can use a qualified native Page in the same Session as
their partition context. The Page can have a valid context while the HTTP
request omits Referer. `Network.getCookies` queries the requested URL with that
Page's native isolation key. Main checks the schemeful top-level site before
and after the query. Same-site document changes and navigation within the Page
can preserve the context.

Chromium determines the request's SameSite eligibility from the native
initiator and destination. The controlled dispatch can supplement its ordinary
Cookie header with eligible partitioned values, including same-site
cross-subdomain cookies. Additions remain within the initial origin and their
own domain, path and expiry. A cross-site request can receive only
SameSite=None additions. Ordinary Cookie order is retained, with known longer
paths inserted first and ordinary-first ties. A newer ordinary value with an
unknown path keeps its position. Values stay in Main and are never written
back to the jar or logged. The [17–18 November 2026 mechanism study](https://github.com/dylaaan-booob/allfold/blob/fc1005a725564d0b4acbfa51200625b376c4c5c0/docs/partitioned-cookie-research.md)
records the observations on the pinned Chromium version.

Main-frame `cf-mitigated: challenge` evidence is associated with its native Page
and request ID through this same event owner, then reset on a new navigation.
That response header remains authoritative when localized verification copy in
`main` resembles readable content; it must still dispatch the page solver.
Subresources never assign that state to the whole page. Every managed Page has
an independent [challenge observer](browser-documents.md#solver-recovery-and-terminal-ownership),
including idle retained targets and user popups. Solver uses only this Session's
verified Page/CDP target and never borrows a pending business request or credentials.
Closing a page waits for its solver cleanup as well as native downloads/destruction.

One `BrowserCooldown` belongs to this Session lifetime. Main-frame responses and
explicitly associated requests observe actual response origins: 429 uses valid
Retry-After or the existing one-second default; 503 requires valid Retry-After.
Unowned subresources retain the existing exclusion. Active waits can only extend
and use the parent's remaining deadline, without a separate 30-second ceiling.
Expiry ends the operation rather than dispatching before Retry-After permits it.
Independent origins remain independent. Refresh, cooldown continuation and
Service reopen use the captured operation signal and native Page and access
bindings. The Python host cancels affected requests when it accepts access
changes. Chromium's own redirect/authentication chain proceeds without host
action replay or a configuration check over the bridge.

Main reads CAS safeStorage when the current authorized school login form needs
credentials. The original native authentication revision, current Document and
paused state still gate submission after the read. CAS writes preflight the
encrypted-store revision, pause and drain affected authentication, then check the
revision again before writing. Python receives the result and revision, while
decrypted credentials remain in Main.

## Managed download contract

`registerDownload` captures owner/attempt, source WebContents, native frame,
Document, expiry, signal, synchronous authority validator and a previously
prepared staging path. Exactly one matching registration may receive an item.
The path is assigned synchronously inside `will-download`, before business
callbacks. The source frame and, when available, initiator origin must match the
captured source Document. URL chains remain business evidence, not a substitute
for native source ownership. WoS additionally keeps its exact results Document,
known overlay rebinding, eight-field/range checks, observed export links and
server-issued path validation.

A missing frame cannot be assigned to the current attempt. An event from an
explicit managed source can be rejected within that Page's scope; missing source
events and unrelated user pages remain unclaimed. A task Page with no registered
download rejects its own unexpected downloads. Multiple candidate registrations
or duplicate items fail the affected attempt and cancel its items, without
touching another Page's item.

Cancellation and timeout cancel an accepted item but retain its terminal promise
until real `done`. An `updated(interrupted)` observation cancels rather than
resumes the item; its eventual `done` state remains distinct from that observation.
WoS reports the interruption after that actual terminal. `waitForDownloads`
waits for all tracked items, or only one source WebContents, and is not shortened
by a task's aborted signal. Source pages remain retained through that wait.
At `done`, that item's deadline timer and abort listener are retired; unrelated
live items retain theirs. Body transfer accepts actual final `completed` even
after an earlier interrupted observation, while still capturing its actual owned
output. Running-item page/access invalidation policy is unchanged.

Disposing a dispatched attempt that never received an item makes its physical
source unsafe until actual WebContents destruction. Elapsed time cannot establish
that the old action ended. The router keeps one owner-free guard per such source,
rejects new registrations before their actions and cancels that source's late
items. Operation cleanup invalidates and closes a guarded retained access page,
waiting for tracked items and actual destruction; an explicit retry can then use
a fresh page. Guards therefore remain bounded by the physical page ledger.
Verified pre-click WoS DOM failures do not create this guard and may retry.
No cancelled response is replaced by a GET, HEAD or `downloadURL` call.

## Electron 45.0.0 capability evidence

`session-downloads.test.cjs` runs the shared production event/router implementation
with a temporary Electron profile, local HTTP server and temporary files through
the normal Electron test entry. It fixes the runtime assertion at 45.0.0.

| Controlled entry | Observed result |
| --- | --- |
| Main-frame form POST, attachment response | Original DownloadItem completed; exact original bytes; one POST with original body, no GET/HEAD |
| Main-frame inline PDF form POST | Scoped response-header override produced original DownloadItem; one POST, exact bytes |
| iframe inline form POST | Source WebContents and the originating child frame matched; original item completed once |
| Popup inline form POST | Popup WebContents/frame matched independently of its opener; original item completed once |
| Two source pages, identical URL | Two independent items/paths/terminal states; two original POSTs, no FIFO or URL assignment |
| No item by expiry, then a late native item | New registration on that source was refused before dispatch; the guard cancelled the late item and survived until actual destruction; a fresh source completed independently |
| Multiple registrations on one source/frame | Item cancelled as ambiguous; neither callback received ownership |
| Source-less `Session.downloadURL` | Native source and frame were null; the router left the unrelated item alone. A fixture-only listener supplied its path |
| Slow POST, source destroyed before headers/handoff | One original request; no item within the bounded observation window |
| Slow attachment POST, source destroyed after handoff | Original item completed; no replacement request |
| Source destroyed after real completion | Completed item and file stayed valid |
| Explicit cancellation during slow transfer | Real `done(cancelled)`; no resume or replacement request |
| Transport disconnect during transfer | Native `updated(interrupted)`, then managed cancel and real `done(cancelled)`; no resume or replacement request |
| Parallel `session.fetch` POST through 307/429 | Distinct native request IDs and observed redirect/final-response facts; later-operation cooldown cancellation sent no request; an independent origin remained usable; server saw no private marker |

Main-frame, iframe and popup form cases supplied a non-null fourth frame argument
on this macOS fixture. Source-present/null-frame refusal is also exercised at the
native event boundary in `session-events.test.cjs`; no reliable real-site mapping
for that case is claimed. `Session.downloadURL` above only tests missing-source
isolation and does not establish original POST/inline preservation.

The measured early-close result covers the local attachment form entry only.
Production retains all managed sources until real item terminal; iframe/popup,
authentication redirects and real WoS early-close behavior are not inferred from
that sample. Inline override is opt-in to an exact registered source/frame and
the response's declared MIME type; unrelated pages' responses are unchanged.
These fixtures establish mechanisms, not PDF validation or a permanent-file/UI
product. Real CARSI/WoS/accounts and CAPTCHA remain separately authorized live
acceptance. The stream and public local-body services have
separate file/database/UI evidence. Native original-response saving is not
accepted merely because these Session cases complete.

The interruption fixture also checks native stderr for Chromium assertion
failures. Electron 45's DownloadItem observer list rejects reentrant cancellation
inside `updated`; the router defers that cancel to the next event-loop turn and
continues retaining the item until real `done`.

## BrowserRuntime Document handoff

Public Download uses a separate fixed body-action capability for qualified R059 current
forms, including GET forms. Before dispatch it transfers
the verified Document's authority to the exact controlled request/frame and
original item; action-created child sources register before their first PDF
headers. It does not globally relax current-Document checks or make read-only
probes execute actions. The [accepted cancellation risk](body-downloads.md#native-output-and-accepted-cancellation-risk)
concerns Chromium's temporary pathname cleanup, not Document authority.

Ordinary R024 GETs use the existing Session stream without an article pre-read.
A necessary Reader can return its actual owned main-frame GET URL, Referer
(including absence), Cookie-progress bit and opaque context key for a subsequent
Session request, even outside its starting
template or without a new DOM link. Those operation-local values do not pass
through durable facts or include Cookie values. The key uses a Session-local
secret and never enters logs. Repeated unchanged observations or Cookie states
stop; real access progress retains the parent budget and operation binding.

The separate `page-resources.fixture.cjs` uses the production Runtime and its current
Document generation checks. A main-frame form POST download invalidates its
captured navigation generation; current-Document validation therefore refuses
that registration and cancels the original item to actual terminal. The local
server observes exactly one POST, no extra GET, and no managed file. This entry
remains refused by that ordinary Document registration; only the dedicated body
handoff supports the qualified action. Its slow source-lifetime case uses one
same-Document `<a download>` GET, held through real `done`. These results and the
Session-level original-POST success above have different seams; neither establishes a permanent requirement to cancel a bound item on page changes. [Browser pages](browser-pages.md) records
physical counts and retention.

PDF source discovery consumes bounded clues and existing response facts; it does
not replace the original DownloadItem mechanisms above. Relative next hops use
the actual final carrier URL. A controlled `session.fetch` caller must retain
the associated request's redirect/final-response evidence: Electron 45 does not
guarantee that its constructed Response supplies a standard final `url`. No extra
HEAD/GET is permitted to recover a URL or probe PDF type. Required platform
Referer and transient signatures belong to the current qualified chain;
credentials cannot be copied to an arbitrary CDN. The
[adopted rules](pdf-source-discovery.md) preserve the distinct platform conditions.
The conditional LWW-to-OCE alternative uses the same Session and existing
Document/access/solver ownership. A fixed boolean capability read observes only
the captured retained target's actual OCE Host, including after a CARSI entry;
OCE navigation revalidates that exact prepared context. LWW authority alone does
not enable it. The known OCE viewer's `file` field supplies a current signed
assets candidate without a new native listener or PDF-byte receiver.

Production collection uses the same Session, origin cooldown and physical
page ledger across foreground Runs and Workspace tasks. Run cancellation carries
only its captured parent identity; it cannot cancel transferred Paper native
requests. Each branch retains its own workflow/task through actual Future/page
cleanup. Switching the displayed Reader/Browser surface does not end that lifetime.


## Body service

`stream_paper_body` is another host-fetch consumer, used by
public Download's single body owner. It waits for business Session identity,
pins applicable prepared access, uses Chromium credentials and native response/
redirect facts, then awaits backpressured pipeline, flush and writer close.
It does not reuse Cover omission or aggregate PDF bytes. Parent stop controls
the entire body. Pure streams and local file actions create no Browser page;
original DownloadItem listeners remain unchanged. See [file lifecycle, optional
fixed API credentials and current redirect scope](body-downloads.md).
