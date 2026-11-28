# Nord Cloud account and document service

This package is the first local reference implementation for a NordOS account service, private cloud documents, and a first-party writing application. “Nord Account,” “Nord Cloud,” and “Nord Write” are proposed working names.

The first local prototype is implemented and tested. There is no public deployment. The [validation record](../docs/CLOUD_VALIDATION.md) reports the observed checks, and the [cloud foundation document](../docs/CLOUD_FOUNDATION.md) describes its architecture, API, scope, and remaining production work.

## Run locally

Use Python 3.13 or later. From the NordOS repository root, create an environment and install the backend dependencies:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r cloud/requirements.lock
```

Choose a persistent data directory outside the source checkout, then start the server:

```sh
.venv/bin/python cloud/serve.py --data-dir "$HOME/.local/share/nordos-cloud" --port 8787
```

The equivalent command in an already active environment is:

```sh
python cloud/serve.py --data-dir <outside-source-directory> --port 8787
```

Replace `<outside-source-directory>` with the directory you chose. Open `http://127.0.0.1:8787/` in a browser. Local mode binds to loopback. The server and writing interface share an origin, and browser-local drafts belong to that origin. Keep the same address and port when returning to the same local drafts.

Cloud account creation is separate from NordOS's local OS login. Writing locally does not require a cloud account. Browser-local drafts use IndexedDB, so export important work before clearing site data or changing browser profiles. Markdown export provides a file under your control.

## Components

- `nordos_cloud/contracts.py` defines validation and shared account/document concepts.
- `nordos_cloud/services.py` enforces account, ownership, and revision policy.
- `nordos_cloud/sqlite_store.py` implements the SQLite persistence adapter.
- `nordos_cloud/http.py` implements the Flask API and browser transport.
- `serve.py` composes and starts the local service.
- `../applications/Nord Write.app/Contents/Resources/` contains the writing interface's `index.html`, `style.css`, and `app.js`.

The direct backend dependency constraints are recorded in `requirements.txt`. `requirements.lock` pins the tested reference environment, including Flask 3.1.3 and argon2-cffi 25.1.0. SQLite is the initial reference storage adapter. The service stores documents and revisions, rather than arbitrary files. The writing application handles local drafts, account sessions, cloud document operations, revision conflict recovery, and Markdown export. The Cutefish desktop client in `../native/` uses the same account and revision API. It owns its local library and writes without a running service.

## API contract

Routes use the `/api/v1` prefix. Begin with `GET /api/v1/session`, which returns `{account: null | {id, email, display_name}, csrf_token}`. Send the returned token in `X-CSRF-Token` for state-changing requests, including account creation and sign-in.

| Method | Route | Operation |
| --- | --- | --- |
| `POST` | `/accounts` | Create an account and sign in. |
| `POST` | `/session` | Sign in. |
| `DELETE` | `/session` | Sign out. |
| `GET` | `/documents` | List owned document summaries, including tombstones. |
| `POST` | `/documents` | Create using `{id, title, body}` and a UUID `id`. |
| `GET` | `/documents/{id}` | Read an owned document. |
| `PUT` | `/documents/{id}` | Save using `{base_revision, title, body}`. |
| `DELETE` | `/documents/{id}` | Delete using `base_revision`. |
| `GET` | `/documents/{id}/versions` | Read saved versions of an owned document. |

A stale revision returns HTTP 409 with `{error: {code: "revision_conflict", message}, document: current}`. Retain the local draft until the conflict is resolved. Every document operation, including history and deletion, requires ownership.

Send `X-Nord-Account` with the intended account ID on document requests to guard against an account switch in another browser tab. A mismatch returns HTTP 409 with error code `session_changed`, without a document payload. Keep the draft associated with its original account when handling that response.

## Verify

From the repository root:

```sh
.venv/bin/python -m unittest discover -s cloud/tests
```

In an active environment, use `python -m unittest discover -s cloud/tests`.

The browser suite uses disposable accounts and a temporary server data directory. Install its optional test dependencies and isolated browser, then run it separately:

```sh
.venv/bin/python -m pip install -r cloud/requirements-test.txt
.venv/bin/python -m playwright install chromium --only-shell
.venv/bin/python cloud/browser_tests/test_write.py -v
```

The November 24, 2026 reference run passed 25 API integration tests and 10 browser workflow tests. These cover private access, offline reopening, interrupted and competing saves, account changes, safe deletion, export, and mobile layout. See the [validation record](../docs/CLOUD_VALIDATION.md) for evidence and limits.

Cloud drafts can reopen offline in the same browser profile using cached public account metadata. They cannot sync until the server confirms the same account. Signing out hides that account's cached documents, including in other open tabs. Browser-local contents are not encrypted by this application.

## Current limits

- The development launcher binds to loopback. A separate private shared-server configuration is available. There is no project-operated public service.
- Cloud accounts have no email verification or account recovery yet.
- The server can read stored document contents. End-to-end encryption is not implemented.
- Storage is document-only. Generic files, attachments, sharing, and collaborative editing are outside this slice.
- Each document is limited to 1 MiB of text. Accounts allow 1,000 documents, including deletion tombstones, and 10 MiB of retained document text and titles across revision snapshots. The most recent 20 snapshots are retained per document. Deletion retains contents and history and does not provide a way to reclaim the account's storage. Permanent purge is not implemented.
- Browser-local drafts depend on the browser profile and site data. Revision history and local drafts do not replace tested backups.
- Production hosting still needs account lifecycle work, abuse controls, migrations, storage limits, backup and restoration, monitoring, TLS, secrets management, and a supported server deployment.

Use the shared-server WSGI configuration below for a private pilot. The [foundation plan](../docs/CLOUD_FOUNDATION.md#path-to-hosted-service) records the phased work toward hosting and NordOS integration.

## Private sync between devices

Run one instance where both computers can reach it. Each person signs into the same Nord Cloud account on their own devices. The web interface is served at that same origin. Writing in the native app works offline, and only drafts explicitly selected for sync enter the account library.

On Debian 13 amd64, install the supplied `nordos-cloud` package. Running `nord-cloud` starts the loopback service with storage owned by the current user. For a shared pilot, install the Debian `gunicorn` package, set `NORD_CLOUD_ORIGIN` and `NORD_CLOUD_DATA_DIR` as shown below, then run `nord-cloud --shared` as the dedicated service account. The launcher uses the packaged application resources and private Python runtime. The reverse proxy handles HTTPS.

When running from source, install the dependencies from `requirements.lock` and a supported Gunicorn release on the server. Keep this source layout or set `NORD_WRITE_RESOURCES` to the directory containing the web interface's `index.html`. Configure a DNS hostname and valid TLS certificate for the reverse proxy. Run the service in an unprivileged account with a persistent private data directory. The following values are examples for a server operator.

```sh
export NORD_CLOUD_ORIGIN=https://write.example.org
export NORD_CLOUD_DATA_DIR=/var/lib/nord-cloud
gunicorn --chdir cloud --bind 127.0.0.1:8787 --workers 1 --threads 4 'wsgi:application()'
```

Give the proxy exclusive access to the backend on that host. For example, a Caddy site can terminate TLS and forward requests to Gunicorn.

```caddyfile
write.example.org {
    reverse_proxy 127.0.0.1:8787
}
```

The factory restricts the accepted hostname, pins browser writes to the configured HTTPS origin and issues Secure, HttpOnly session cookies. The native client verifies TLS with the operating system's certificate store. Enter the same origin in Nord Write on both devices. Select a device draft and choose the control to sync that draft. Syncing the library brings account documents onto the second device. Sign out hides that account's local copies. Changing servers or accounts keeps their drafts separate.

The built-in sign-up limiter is per server process. This configuration uses one worker. The proxy's loopback address can be shared by all clients for rate limiting. Place the pilot behind private network access control, arrange backups of the SQLite database with its backup API, and test restoration. Public registration, recovery, monitoring and larger deployments still need operational work. [Flask's Gunicorn deployment guide](https://flask.palletsprojects.com/en/stable/deploying/gunicorn/) and [Caddy reverse proxy configuration](https://caddyserver.com/docs/caddyfile/directives/reverse_proxy) describe the server and proxy options.
