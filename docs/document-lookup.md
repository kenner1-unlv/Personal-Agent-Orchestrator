# Local document lookup

The approved email repository is the source of truth. Trello, Filebot, board login,
model inference and cloud OCR are not used by this route. The chat reader uses the
existing enrolled PostgreSQL snapshot and original archive. Changing repositories
requires enrolling the new scope and archive, not passing a path in a message.

Try "Where is the Acme invoice 101?", "/file raw glass 750ml", or "/file PO 238".
The reader matches normalized terms in filenames, authorized email metadata and local
document sections. Glass/bottles/BTL are related terms. Bare units need a configured
bottle supplier sender address. Neither material matches nor OCR prove packaging state.
Up to three distinct originals are shown with filename, email location when enabled,
and a relevant page, paragraph, table or worksheet row when available. A location is
a search hint, not proof of every term on that page. OCR matches are labeled. No direct
attachment sending, calculated totals, exhaustive claims or training.

## Operator setup after review

1. Build the isolated parser on the operator host:
   `docker build -f Dockerfile.documents -t pao-local-documents .`.
   Record its immutable local image ID with `docker image inspect --format '{{.Id}}' pao-local-documents`.
   Only the trusted operator needs Docker access. Never mount a Docker socket in chat.
2. Use a private retrieval policy for the approved archive, scope and SELECT-only
   reader. Enable `document_lookup` and optionally `email_metadata`. The operator's
   archive and connection-file paths must resolve on the operator host. No index pin is
   required for filename-only lookup. Optional `bottle_suppliers` entries are exact
   sender addresses, not authenticated proof of supplier identity.
3. Run `python -m pao.local_documents --policy PRIVATE_POLICY --image sha256:IMAGE_ID --output NEW_PRIVATE_FILE --limit 50`.
   Write outside source and outside the originals into an owner-only directory. The output
   contains private extracted text. The operator prints counts and a checksum, not file contents.
   Check all pending, failed and partial counts. For the next bounded pass, set the operator
   policy's `document_index` to an object with `path` and `sha256` for the prior output.
   The same scope and parser are required. Unreadable and empty items are skipped on resume;
   rebuild without the previous pin to retry them. Cache reuse is by original SHA-256.
4. Mount the chosen immutable output read-only for the chat service. Set its private policy's
   `document_index` to the in-container absolute path and matching checksum. Stop the idle
   poller before replacing policy and restarting. Verify an owner lookup and the source.
   Roll back by restoring the earlier policy and restarting. No automatic scheduler is changed.

The index never grants access. Only current authorized attachment links participate.
Recheck the completion marker, parent, ordinal, filename and original hash before rendering.
Recheck the current scope, owner and index pin before sending. A stale or changed binding
fails closed. No-match means not found in available evidence, not absent from the mailbox.

## Limits

One network-disabled, non-root, read-only container per original, no host mounts. PDF pages
use native text first; only pages without text use local English OCR. JPEG and PNG images
under 8 KiB or with obvious logo/signature names are excluded from OCR but retained in the
archive. DOC/DOCX, XLS/XLSX (cached values, no formula execution), TXT, CSV and TSV are
supported by the parser. No macros, external fetches or link following. Blank pages,
unsupported layouts and OCR errors can leave gaps. No claim of complete extraction.
Limits include 16 MiB per input, 32 PDF pages, 4,000 sections, 512 KiB text per file,
64 MiB index, 10,000 indexed originals and 50,000 attachment links per search. The chat
service never executes the parser. This is a local candidate, not a live installation.
