# UdyamAI local advisor services

The backend remains FastAPI + local Ollama. Scheme retrieval uses the central-government PDFs in `data/Schemes/Central/raw/`, a local ChromaDB collection, and the local Ollama embedding API.

## Runtime setup

Use Python 3.12 for a reproducible install. ChromaDB currently depends on `onnxruntime`; the workspace's Python 3.15 installation has no compatible macOS wheel even though UdyamAI supplies embeddings directly from Ollama.

From the repository root:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
ollama pull gemma3:4b
ollama pull bge-m3
```

BGE-M3 is used only for embeddings; Gemma remains the advisor model. The indexer verifies that Ollama returns 1,024-dimensional vectors. It records the embedding model digest in Chroma metadata and refuses to query or index with a changed digest.

## Indexing central scheme documents

Run this command from the repository root:

```sh
python -m backend.services.scheme_ingestion
```

The index is persisted under `data/Schemes/Central/ChromaDB/`. Structured extraction metadata and active document hashes are stored in `data/Schemes/Central/schemes.sqlite3`; the detailed PDF/OCR audit is written to `data/Schemes/Central/ingestion_report.json`. Re-running the command skips unchanged documents and safely replaces changed document chunks. Original PDFs are read-only inputs.

OCR is attempted only for pages without extractable text. The audit records OCR language availability, unreadable pages, duplicates, failed PDFs, page counts, and extracted scheme-name candidates. Install Tesseract plus the Hindi language data if scanned Hindi PDFs are added.

The local API exposes hybrid central-scheme search at `POST /api/schemes/search`. Retrieval results cite the source PDF and page. Application status and eligibility remain unverified unless the documents establish them; historical documents are not treated as confirmation that applications are currently open.

## Account authentication

The backend provides `POST /api/auth/register`, `POST /api/auth/login`,
`POST /api/auth/logout`, and `GET /api/auth/me`. Registration and login use
email and password; passwords are hashed with Argon2id. Account records,
hashed opaque authentication-session tokens, and login-rate-limit records use
`data/founder_context.sqlite3`. The `udyamai_session` cookie is HttpOnly,
SameSite=Lax, Secure over HTTPS, and expires after 30 days.

This is the authentication foundation only: it does not yet provide frontend
registration screens, onboarding, or password recovery. The current-user
endpoint returns account identity, not an onboarding profile.

## Plan workspace

The four Plan workflows use the existing Gemma-backed `POST /api/ai/chat`
route. Structured generations set `stateless_workflow: true`, so they use the
confirmed founder profile where available without writing Plan prompts or
outputs into AI Co-Founder conversation history or replacing the saved profile.
`response_tokens` can raise the Ollama output budget for longer structured
documents and is bounded by the API. Financial feasibility and any supplied
financial inputs in plans and pitches use the existing deterministic
calculators; Gemma receives those results for explanation and must not
recalculate them.

Plan inputs and generated outputs are persisted separately from founder
profiles and AI Co-Founder conversation history. `POST /api/plan/history`
creates a saved submission with `workflow`, `action`, `inputs`, and `state`;
the supported workflows are `idea`, `numbers`, `businessPlan`, and `funding`.
The generated state can be written back to that specific submission with
`PUT /api/plan/history/{record_id}`. A new submission creates a separate
record rather than replacing an older Plan.

`GET /api/plan/history` lists records with `limit`/`offset` pagination (50
records by default, at most 100 per page). `DELETE
/api/plan/history/{record_id}` removes a record only when it belongs to the
current session. Authenticated records are scoped to the account session;
guest records use the existing HttpOnly guest-session cookie and remain
separate from account records. The owner is always derived server-side, never
from request data. Inputs are capped at 64 KiB and saved Plan state at 128 KiB.

## Financial calculation history

Completed calculator snapshots can be saved to an authenticated account with
`POST /api/finance/calculation-history` using
`{"calculator_type":"startupBudget","inputs":{},"results":{"valid":true}}`.
The calculator type must be one of `startupBudget`, `productCosting`,
`sellingPrice`, `profitLoss`, `unitEconomics`, `breakEven`, `cashFlow`, or
`scenarios`. Inputs and results are stored as immutable JSON snapshots, capped
at 64 KiB each. Results must identify a completed calculation with
`valid: true` or `ok: true`.

`GET /api/finance/calculation-history` lists the signed-in account's records.
It accepts an optional `calculator_type` filter and `limit`/`offset` pagination
(50 records by default, at most 100 per page). `DELETE
/api/finance/calculation-history/{record_id}` removes a record only when it
belongs to the signed-in account. All three endpoints require the HttpOnly
account session; the account scope is derived from that session, never from a
client-supplied account identifier. Records share the founder-context SQLite
database and are isolated by the internal account session key.

Guests can save calculation snapshots only in browser-local storage; these are
not account records and do not sync across devices. Signing in loads only the
authenticated account's server-side history.

The authenticated Financial Dashboard in the Money view reads only these
server-side calculation-history APIs. It does not infer actual revenue,
expenses, profit or cash transactions from projections. Guest users see an
account-required state rather than account data.

## Guest memory and answer usage

Anonymous context and the 20-answer usage counter are stored in `data/founder_context.sqlite3`, scoped by a random HttpOnly guest-session cookie and business ID. Guest context is not account-owned; do not treat the guest-session mechanism as account-level access control.

On successful registration or login, the backend claims the guest session
identified by the existing guest cookie in the same SQLite transaction that
creates the account session. Context rows move to a stable internal account
scope; the old guest session is marked claimed and its cookie is rotated.
Client-supplied guest IDs are not used. The chat uses the validated account
session to load and save founder context after migration.

When a founder fact conflicts with an existing account fact, the account fact
remains active and the guest value is kept as an unresolved conflict. Exact
duplicate conversation messages are deduplicated; distinct messages retain
their timestamps and business IDs. Account active-business selection wins
when both scopes already have one; the prior guest selection is retained with
the `claimed_guest_sessions` row (`guest_business_id`, `guest_industry`, and
`guest_business_updated_at`). That archived selection can be recovered by
reading the claim row, but there is currently no service method or API for
retrieving or restoring it.

Authenticated chat treats the persisted account profile as authoritative and
does not save the chat request's `founder_profile` payload. Intentional profile
changes can be submitted through `PUT /api/auth/profile`; explicit founder
statements recognized in conversation continue to update supported facts.
Malformed or missing legacy fact JSON remains unchanged in SQLite, is excluded
from confirmed facts, and is surfaced as unavailable diagnostic metadata.

Guest answer counts are transferred into the account’s historical usage row
once. Authenticated chats are not subject to the guest quota; pending guest
reservations move with their request IDs so in-flight responses can complete
and be counted once. After logout, a newly rotated guest session is a separate
anonymous session with its own 20-answer allowance; the claimed count remains
on the account and is not copied into that new session. The guest session
active at logout is tombstoned so its old cookie cannot be replayed or claimed.

Local Chroma and founder-memory databases are intentionally excluded from source control. The ingestion audit report is retained for review.
