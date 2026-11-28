# NordOS cloud prototype validation

Verified November 24, 2026. This is a local prototype of Nord Account, document storage, and the Nord Write browser application. These remain working product names.

## Observed result

The reference run passed **24 API integration tests** and **10 browser workflow tests**. Python compilation and the repository whitespace check also passed.

The environment used Python 3.13.5 on Linux amd64, Flask 3.1.3, argon2-cffi 25.1.0, and Playwright 1.65.2 with Chromium Headless Shell 159.0.8154.6. `cloud/requirements.lock` records the runtime dependencies. Test accounts, documents, and databases were disposable. They are excluded from the source package.

## Account and storage checks

- Account validation, normalized email, password hashing, and controlled malformed-input errors.
- Sign-in, sign-out, opaque session tokens, expiry, revocation, and session rotation.
- CSRF, origin checks, trusted hosts, cookie flags, request limits, and the reference rate limiter.
- Ownership enforcement for document listing, reading, creation, updates, deletion, and history.
- Expected-account checks during a shared-cookie account change.
- Durable documents and sessions after recreating the server from the same data directory.
- Atomic revisions when two saves compete, stale updates and deletes, bounded history, tombstones, and restoration through the API.
- Transactional quota failures and deletion when storage is full.

## Browser checks

1. Create a device draft, reopen it, export its actual Markdown text, edit offline, and reload the cached application offline.
2. Create an account, explicitly copy a device draft to cloud storage, and open it in another browser session.
3. Make conflicting online and offline edits, review both versions, and retain both as separate documents.
4. Reopen a cached cloud draft offline, reconnect and sync, then verify sign-out prevents offline account reopening.
5. Change accounts in another tab while a draft is pending and verify it never uploads into the new account.
6. Preserve both versions when two offline tabs edit the same device draft.
7. Keep text typed while an earlier cloud save is waiting for acknowledgement.
8. Apply a remote update and deletion without creating recovered blank documents.
9. Reject a stale local deletion that would erase writing saved by another tab.
10. Preserve a local draft that arrives while a cloud deletion is being applied.

The suite also checks a 390 × 844 layout for horizontal overflow and captures a 1360 × 900 desktop view. The screenshots were visually inspected.

## Reproduce

From the repository root, after following `cloud/README.md`:

```sh
.venv/bin/python -m unittest discover -s cloud/tests -v
.venv/bin/python cloud/browser_tests/test_write.py -v
python3 -m compileall -q cloud
git diff --check
```

Install the optional browser-test dependencies and Chromium as described in that guide. Browser tests start their own loopback server on a free port and remove their temporary server data afterwards. `--artifacts <directory>` saves workflow screenshots.

## Limits of this result

This result demonstrates local behavior and two browser sessions. It does not establish a publicly hosted cloud service, production capacity, a security audit, or behavior on physical MacBook hardware. Firefox, Safari, and a native NordOS application host have not been tested. The Typewriter ISO has not been rebuilt around this client.

Document storage is the first storage capability. Arbitrary files, attachments, sharing, collaboration, email verification, account recovery, permanent data purge, and end-to-end encryption remain unimplemented. Server-side history is limited to 20 snapshots per document. Browser drafts depend on the browser profile and its site storage.

The server can read stored contents, and browser drafts are not encrypted by the app. Cloud accounts are distinct from local OS accounts. Production deployment, account lifecycle, backup restoration, and native integration remain the next phases in `CLOUD_FOUNDATION.md`.
