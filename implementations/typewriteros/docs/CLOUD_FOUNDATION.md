# NordOS cloud foundation

Working proposal • November 24, 2026

David's new direction is to build NordOS's own account, cloud storage, and writing software. This first prototype exercises those responsibilities together while retaining the modular boundaries in [the system architecture](SYSTEM_ARCHITECTURE.md). The local reference implementation passed its first API and browser workflow checks on November 24, 2026. The [validation record](CLOUD_VALIDATION.md) gives the observed evidence and limits. There is no public deployment.

“Nord Account,” “Nord Cloud,” and “Nord Write” are working names proposed for this slice. They are not finalized product names or additional accepted platform contracts.

## First scope

The first useful loop is to write a document locally, create a cloud account, save the document to that account, and open it from another signed-in session. A stale save must preserve the new local work and offer a recovery choice rather than silently replacing another revision.

The storage service initially stores writing documents and their revisions. It is not yet a general file drive. There are no shared documents, public links, collaborative editing, attachment storage, email verification, or account recovery.

The reference adapter limits a document to 1 MiB of text and an account to 1,000 documents, including deletion tombstones. The account's 10 MiB quota includes retained snapshot text and titles, with the most recent 20 snapshots kept per document. Deletion retains content and history. There is no permanent purge or storage-reclamation operation yet, so these limits require recovery work before broader use.

Writing remains available without a cloud account. Browser-local drafts use IndexedDB and can be exported as Markdown. Browser storage is not an independent backup; clearing the site's data or losing the browser profile can remove those drafts. Local OS login and cloud identity are separate. Signing out of the cloud does not sign out of NordOS, and the installer does not provision a cloud account.

The server can read the contents it stores. This prototype does not implement end-to-end encryption. Password protection and account ownership checks do not establish end-to-end encryption for documents.

## Responsibility boundaries

| Component | Source | Owner and responsibility |
| --- | --- | --- |
| Shared contracts | `cloud/nordos_cloud/contracts.py` | Account and document concepts, validation, and operation results without a graphical interface or Linux identity dependency. |
| Services | `cloud/nordos_cloud/services.py` | Account sessions, document ownership, revision policy, and authoritative operations. |
| Reference persistence adapter | `cloud/nordos_cloud/sqlite_store.py` | SQLite transactions and durable server state. Database details do not define the public document model. |
| HTTP transport | `cloud/nordos_cloud/http.py` | Versioned requests and responses, browser sessions, CSRF validation, and delivery of the writing interface. |
| Server composition | `cloud/serve.py` | Select the local data directory, compose the service and adapter, and bind the local server. |
| Writing application | `applications/Nord Write.app/Contents/Resources/` | Document navigation, editor, local drafts, sign-in, save status, export, and conflict recovery. |

The backend uses Python 3.13 or later, Flask, argon2-cffi, and a SQLite reference adapter. `cloud/requirements.txt` records direct dependency constraints, while `cloud/requirements.lock` pins the tested reference environment with Flask 3.1.3 and argon2-cffi 25.1.0. The writing resources are HTML, CSS, and JavaScript. This `.app` source location preserves an application identity without claiming that a native launcher or toolkit integration is already implemented. Native host integration is deferred.

These are logical boundaries. The first server can run in one process. Remote hosting, a different database, or a future native writer should not require moving ownership checks into a user interface. Future OS clients can use the System Library to consume these capabilities without depending on the writing application being open.

Cloud account identifiers are independent of Linux usernames and local user IDs. Documents have stable UUIDs, account ownership, and revisions. The selected data directory holds durable server state outside the source checkout. Application resources and installed code remain separate from documents.

## First API

All routes below are under `/api/v1`. The first browser client and API share one local origin.

| Method and path | Purpose and request |
| --- | --- |
| `GET /session` | Return `{account: null | {id, email, display_name}, csrf_token}` for the current session. |
| `POST /accounts` | Create an account and sign in. |
| `POST /session` | Sign in to an existing account. |
| `DELETE /session` | Sign out. |
| `GET /documents` | List the current account's document summaries, including deletion tombstones. |
| `POST /documents` | Create a document using `{id, title, body}`, where `id` is a UUID. |
| `GET /documents/{id}` | Read an owned document. |
| `PUT /documents/{id}` | Save `{base_revision, title, body}` against the observed revision. |
| `DELETE /documents/{id}` | Delete an owned document using `base_revision`. |
| `GET /documents/{id}/versions` | Read the owned document's saved versions. |

Mutation requests use `X-CSRF-Token` obtained from `GET /session`. The header is required for account creation and sign-in as well as document operations. A client must refresh its session information when the authentication state changes.

Document clients can also send `X-Nord-Account` with the account ID the operation is intended for. A different current account returns HTTP 409 with error code `session_changed`. The writer should use this assertion because browser cookies are shared across tabs; switching accounts in one tab must not upload another tab's private draft into the new account.

When the supplied revision is stale, the response is HTTP 409 with `{error: {code: "revision_conflict", message}, document: current}`. The writer must retain its local draft and display the competing saved revision. An ownership check applies to document contents, summaries, mutations, tombstones, and version history.

Tombstones let another session observe a deletion. A saved revision is application history, not a complete backup or a guarantee that every keystroke has reached the server. The interface must distinguish a local draft from an acknowledged server save.

## Running and checking the prototype

See [the cloud package guide](../cloud/README.md) for environment setup and startup. The local server binds to loopback and is intended to be opened at `http://127.0.0.1:8787/`. It is not publicly deployed.

Run the automated suite from the repository root with the configured Python environment:

```sh
python -m unittest discover -s cloud/tests
```

Tests should exercise account creation, sign-in and sign-out, session and CSRF enforcement, cross-account access denial, durable persistence, version history, stale saves, and deletion. The graphical review should also verify that offline drafts persist after reopening the interface, a failed cloud save retains the local draft, a conflict can be recovered without data loss, and Markdown export contains the actual writing.

The [validation record](CLOUD_VALIDATION.md) reports 24 passing API tests and 10 passing browser workflow tests. Native application hosting, physical-device testing, backup restoration, and public hosting remain outside that result.

## Path to hosted service

1. **Local document loop implemented.** The account, editor, persistence, ownership, conflict, and export checks passed in the reference environment. Keep recoverable drafts while extending device and browser coverage.
2. **Complete account lifecycle.** Add verified email, account recovery, credential changes, session management, abuse controls, and a deliberate process for account and data deletion. Review authentication and authorization independently.
3. **Prepare durable operations.** Establish schema migrations, storage limits, backup and restoration exercises, monitoring, service updates, and documented retention. Keep the first document store distinct from a later general file service.
4. **Choose and prepare hosting.** Select a host and domain, terminate TLS, configure secure production sessions and reverse-proxy trust, manage secrets, and run the server through a supported production deployment. Review data location and operational access before accepting real cloud documents.
5. **Integrate NordOS clients.** Add a native application host and shared account/document clients, then exercise the writing appliance with intermittent connectivity. Continue to support local writing and export when the service is unavailable.

These phases describe remaining engineering work. They do not imply that public hosting, account recovery, general file storage, or native system integration is implemented.

## Implementation references

- [Flask security considerations](https://flask.palletsprojects.com/en/stable/web-security/) covers request limits, CSRF, browser security headers, cookie settings, and trusted hosts used in reviewing this transport.
- [argon2-cffi API reference](https://argon2-cffi.readthedocs.io/en/stable/api.html) documents the high-level `PasswordHasher`, Argon2id defaults, verification, and checking whether a password hash needs updating.
