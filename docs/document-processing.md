# Document Processing

Successful acquisition records the file type from the original's PDF signature.
Bodies and PDF Supplements enter the same Repository queue. The acquisition
transaction records pending first processing for the newly associated PDF.
A non-PDF Supplement remains available as an original.

Each material uses its Paper UUID and stable suffix. Its managed files live under
`Documents/<Paper UUID>/<suffix>/`. The original file and each published output
group have their own exact operation paths. Repair and replacement preserve the
material ID. Locate returns the physical path for the current association, so an
earlier path never resolves to a newer original or output group.

The host starts one local subprocess at a time. It pins the current original and
staging directory, records the start and releases the converter. PyMuPDF 2.2 uses
Layout with OCR, embedded images, headers and footers disabled. The converter uses
native Markdown and region order. It crops returned formula, table and picture
regions at 200 DPI in opaque RGB PNG on the same open Document. This keeps native
layout coordinates aligned on rotated pages. A table without usable upstream
layout geometry may be absent. The converter closes the PDF without saving it.

`document.md`, `assets/` and `pages.json` are one result. Each page map entry has
`page`, `start_line` and `end_line`. Values start at 1 and both line endpoints are
inclusive in the final Markdown. Each blank page occupies an empty line. Image
basenames include the original PDF page and that page's region image sequence.

Pending first processing resumes at Repository bind. Failed, cancelled and
interrupted attempts can be retried explicitly. Browser Reset, browsing and
Workspace selection leave the local queue running. Repository maintenance and
shutdown revoke execution and wait for the exact child to exit. The child
also exits if it loses contact with its parent.

Explicit processing uses the task ID observed in a Paper Read. It preserves the
current result while work runs and after a failure or cancellation. A successful
new result is published as one group and supersedes the previous group. If an
original is missing, its applicable derived files can still be located. The
processed result applies to its associated original. While formal acquisition
is pending or ends in failure or cancellation, the previous association and its
processed result remain current. A successful repair or replacement clears
the previous result and fences its old processing task. A PDF replacement
starts its own first processing. Markdown and diagnostic
warnings describe the converter's output. Use the source PDF to verify a relevant
detail or check an omitted region. If the Markdown contains Unicode replacement
characters (U+FFFD), one warning lists the affected PDF pages. If the list exceeds
the warning limit, it gives the count and the first affected pages. Use
`pages.json` to trace any remaining replacement characters to the source PDF.

The list's `processed_available` field reflects the saved result association.
Details and Locate check the result directory, page map, Markdown and assets
at their managed locations. They report the version captured when the result's
original was acquired.

Read and locate operations are described in [Research MCP](research.md).
