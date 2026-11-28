'use strict';

(() => {
  const $ = id => document.getElementById(id);
  const state = {
    db: null, documents: new Map(), active: null, scope: 'local', account: null,
    csrf: null, needsSignin: false, offlineProfile: false, networkDown: !navigator.onLine, storageFailed: false,
    pending: new Set(), writing: new Map(), syncing: new Map(), docSyncing: new WeakMap(), timers: new Map(),
    epoch: 0, refresh: null, creatingAccount: false, deleting: false, authBusy: false
  };
  const preference = {
    get(key) { try { return localStorage.getItem(`nord-write:${key}`); } catch { return null; } },
    set(key, value) { try { localStorage.setItem(`nord-write:${key}`, value); } catch { /* Drafts use the database. */ } }
  };
  const isCloud = doc => !!doc && doc.scope.startsWith('account:');
  const keyFor = (scope, id) => `${scope}/${id}`;
  const currentAccountScope = () => state.account ? `account:${state.account.id}` : null;
  const activeDocument = () => state.active ? state.documents.get(state.active) : null;
  const titleOf = doc => doc.title.trim() || 'Untitled';
  const copyOf = doc => JSON.parse(JSON.stringify(doc));
  const uuid = () => {
    if (crypto.randomUUID) return crypto.randomUUID();
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64; bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  };
  let storageQueue = Promise.resolve();
  let toastTimer;
  function toast(message, duration = 5500) {
    $('toast').textContent = message; $('toast').hidden = false;
    clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('toast').hidden = true; }, duration);
  }
  function openDialog(id) { if (!$(id).open) $(id).showModal(); }
  function showError(id, message) { $(id).textContent = message || ''; $(id).hidden = !message; }
  function storageFailure(error) {
    state.storageFailed = true; $('storage-error').hidden = false;
    renderStatus();
    console.error('The device could not save a draft.', error);
  }
  async function openDatabase() {
    return new Promise((resolve, reject) => {
      const request = indexedDB.open('nord-write', 1);
      request.onupgradeneeded = () => {
        const store = request.result.createObjectStore('drafts', { keyPath: 'key' });
        store.createIndex('scope', 'scope');
      };
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error('Another window is holding device storage open.'));
      request.onsuccess = () => {
        request.result.onversionchange = () => request.result.close();
        resolve(request.result);
      };
    });
  }
  async function loadScope(scope) {
    if (!state.db) return;
    const values = await new Promise((resolve, reject) => {
      const request = state.db.transaction('drafts').objectStore('drafts').index('scope').getAll(scope);
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
    });
    for (const doc of values) {
      // A newer in-memory draft may still have a device write in progress.
      if (!state.documents.has(doc.key)) state.documents.set(doc.key, doc);
    }
  }
  function persist(doc) {
    state.documents.set(doc.key, doc);
    const contents = copyOf(doc);
    state.writing.set(doc, (state.writing.get(doc) || 0) + 1);
    // Serialize this window's saves while checking the durable token in the
    // same transaction. Another window must never displace an unsynced branch.
    const operation = storageQueue.then(() => new Promise((resolve, reject) => {
      if (!state.db) { reject(new Error('Device storage is unavailable.')); return; }
      let transaction; let savedToken; let branched = false;
      try {
        transaction = state.db.transaction('drafts', 'readwrite');
        const store = transaction.objectStore('drafts');
        const originalKey = doc.key;
        const expectedToken = doc.storage_token;
        const snapshot = { ...contents, id: doc.id, key: doc.key, scope: doc.scope,
          revision: doc.revision, conflict: doc.conflict, dirty: doc.dirty, deleted_at: doc.deleted_at };
        if (doc.id !== contents.id) snapshot.title = doc.title;
        const request = store.get(originalKey);
        request.onsuccess = () => {
          const existing = request.result;
          const changedElsewhere = existing && existing.storage_token !== expectedToken &&
            (existing.title !== snapshot.title || existing.body !== snapshot.body || !!existing.deleted_at !== !!snapshot.deleted_at);
          if (changedElsewhere && snapshot.deleted_at) {
            // A server deletion remains a deletion. Preserve a displaced device
            // branch separately, without turning the empty tombstone into a draft.
            if (!existing.deleted_at) {
              const id = uuid(); const nextKey = keyFor(doc.scope, id);
              const recovery = { ...existing, id, key: nextKey,
                title: `${titleOf(existing).slice(0, 175)} (recovered)`, revision: 0,
                dirty: isCloud(doc), conflict: null, deleted_at: null, _edit: 0,
                storage_token: uuid(), local_updated_at: new Date().toISOString() };
              store.put(recovery); state.documents.set(nextKey, recovery);
              branched = true;
            }
          } else if (changedElsewhere) {
            const id = uuid(); const nextKey = keyFor(doc.scope, id);
            const recoveredTitle = `${titleOf(doc).slice(0, 175)} (recovered)`;
            Object.assign(doc, { id, key: nextKey, title: recoveredTitle, revision: 0,
              dirty: isCloud(doc), conflict: null, deleted_at: null });
            Object.assign(snapshot, { id, key: nextKey, title: recoveredTitle, revision: 0,
              dirty: isCloud(doc), conflict: null, deleted_at: null });
            state.documents.set(originalKey, existing); state.documents.set(nextKey, doc);
            if (state.active === originalKey) state.active = nextKey;
            preference.set(`active:${doc.scope}`, id); branched = true;
          }
          savedToken = uuid(); snapshot.storage_token = savedToken;
          store.put(snapshot);
        };
      } catch (error) { reject(error); return; }
      transaction.oncomplete = () => {
        doc.storage_token = savedToken;
        if (branched) {
          toast('Another window saved a different draft. Both versions are kept in separate documents.', 8000);
          renderEditor(true);
        }
        resolve();
      };
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error || new Error('Device save was interrupted.'));
    }));
    storageQueue = operation.catch(() => {});
    state.pending.add(operation); renderStatus();
    operation.then(() => {}, storageFailure).finally(() => {
      state.pending.delete(operation);
      const count = (state.writing.get(doc) || 1) - 1;
      if (count) state.writing.set(doc, count); else state.writing.delete(doc);
      renderStatus();
    });
    return operation;
  }
  async function removeLocal(doc) {
    await new Promise((resolve, reject) => {
      const transaction = state.db.transaction('drafts', 'readwrite');
      const store = transaction.objectStore('drafts');
      const request = store.get(doc.key);
      request.onsuccess = () => {
        if (request.result && request.result.storage_token !== doc.storage_token) {
          reject(new Error('Another window changed this draft. Refresh this page before deleting it.'));
          transaction.abort();
        } else store.delete(doc.key);
      };
      transaction.oncomplete = resolve;
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error || new Error('The draft was kept on this device.'));
    });
    state.documents.delete(doc.key);
  }
  async function finishDeviceWrites() { await Promise.all([...state.pending]); }
  function visibleDocuments() {
    const query = $('search').value.trim().toLocaleLowerCase();
    return [...state.documents.values()].filter(doc => doc.scope === state.scope && !doc.deleted_at &&
      (!query || titleOf(doc).toLocaleLowerCase().includes(query) || doc.body.toLocaleLowerCase().includes(query)))
      .sort((a, b) => (b.local_updated_at || b.updated_at || '').localeCompare(a.local_updated_at || a.updated_at || ''));
  }
  function friendlyDate(value) {
    if (!value) return 'Just now';
    const date = new Date(value); if (Number.isNaN(date.getTime())) return 'Just now';
    const now = new Date();
    if (date.toDateString() === now.toDateString()) return 'Today';
    return date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }
  function renderList() {
    const docs = visibleDocuments();
    $('document-list').replaceChildren(); $('document-count').textContent = String(docs.length);
    if (!docs.length) {
      const text = document.createElement('p'); text.className = 'list-empty';
      text.textContent = $('search').value ? 'No documents match your search.' : state.scope === 'local'
        ? 'A new thought belongs here. Start a document whenever you’re ready.'
        : 'Your cloud documents will appear here. Start a new one or make a cloud copy of a device draft.';
      $('document-list').append(text); return;
    }
    for (const doc of docs) {
      const row = document.createElement('button'); row.className = 'document-row';
      row.dataset.documentId = doc.id;
      if (doc.key === state.active) { row.classList.add('active'); row.setAttribute('aria-current', 'page'); }
      const title = document.createElement('strong'); title.textContent = titleOf(doc);
      const preview = document.createElement('span'); preview.className = 'row-preview';
      preview.textContent = doc.body.trim().replace(/\s+/g, ' ').slice(0, 85) || 'A page waiting for you.';
      const date = document.createElement('span'); date.className = 'row-date';
      date.textContent = friendlyDate(doc.local_updated_at || doc.updated_at);
      if (doc.conflict || (isCloud(doc) && doc.dirty)) {
        const dot = document.createElement('span'); dot.className = `row-dot${doc.conflict ? ' conflicted' : ''}`;
        dot.setAttribute('aria-label', doc.conflict ? 'Version review needed' : 'Waiting to sync'); date.prepend(dot);
      }
      row.append(title, preview, date); row.addEventListener('click', () => selectDocument(doc.key));
      $('document-list').append(row);
    }
  }
  function renderAccount() {
    const account = state.account;
    $('account-name').textContent = account ? account.display_name : 'Make room for more';
    $('account-detail').textContent = account ? state.needsSignin ? 'Sign in again to sync' : state.offlineProfile ? 'Offline · writing on this device' : 'Your Nord Account' : 'Sign in to sync your writing';
    $('account-avatar').textContent = account ? Array.from(account.display_name || account.email)[0].toLocaleUpperCase() : 'N';
    $('local-scope').classList.toggle('selected', state.scope === 'local');
    $('local-scope').setAttribute('aria-pressed', String(state.scope === 'local'));
    $('cloud-scope').classList.toggle('selected', state.scope !== 'local');
    $('cloud-scope').setAttribute('aria-pressed', String(state.scope !== 'local'));
    $('list-heading').textContent = state.scope === 'local' ? 'DEVICE DOCUMENTS' : 'CLOUD DOCUMENTS';
    $('sidebar-note').textContent = state.scope === 'local'
      ? 'Local preview · drafts stay in this browser. Export a copy whenever you like.'
      : 'Local preview · cloud documents are also kept on this device for offline writing.';
  }
  function renderStatus() {
    const doc = activeDocument(); let message = 'Ready when you are'; let style = '';
    if (doc) {
      if (state.storageFailed) { message = 'Device save failed · export your draft'; style = 'error'; }
      else if (state.writing.has(doc)) { message = 'Saving on this device…'; style = 'waiting'; }
      else if (!isCloud(doc)) message = 'Saved on this device';
      else if (doc.conflict) { message = 'Saved on device · review versions'; style = 'waiting'; }
      else if (state.needsSignin) { message = 'Saved on device · sign in to sync'; style = 'waiting'; }
      else if (state.offlineProfile) { message = 'Saved on device · waiting for connection'; style = 'waiting'; }
      else if (doc.sync_error) { message = doc.sync_error; style = 'error'; }
      else if (doc.dirty || state.syncing.has(doc.key)) {
        message = state.networkDown ? 'Saved on device · waiting for connection' : 'Saved on device · syncing…'; style = 'waiting';
      } else message = 'Saved to Nord Cloud';
    }
    $('status-text').textContent = message; $('save-status').className = `save-status ${style}`;
    $('delete-document').disabled = !doc || state.deleting || (isCloud(doc) && (doc.dirty || !!doc.conflict || state.syncing.has(doc.key)));
  }
  function wordCount(body) {
    if (typeof Intl.Segmenter === 'function') {
      return [...new Intl.Segmenter(undefined, { granularity: 'word' }).segment(body)].filter(part => part.isWordLike).length;
    }
    return body.trim() ? body.trim().split(/\s+/u).length : 0;
  }
  function renderChrome() {
    const doc = activeDocument(); renderList(); renderAccount(); renderStatus();
    $('location-label').textContent = state.scope === 'local' ? 'On this device' : 'Nord Cloud';
    $('breadcrumb-title').textContent = doc ? titleOf(doc) : 'Your writing';
    $('cloud-copy').hidden = !doc || isCloud(doc);
    $('export-document').disabled = !doc;
    $('conflict-banner').hidden = !doc?.conflict;
    $('word-count').textContent = doc ? `${wordCount(doc.body).toLocaleString()} words · ${doc.body.length.toLocaleString()} characters` : 'A clear page, a fresh start.';
    $('document-date').textContent = doc ? friendlyDate(doc.local_updated_at || doc.updated_at) : '';
    $('document-location').textContent = doc && isCloud(doc) ? 'NORD CLOUD DOCUMENT' : 'DEVICE DRAFT';
    document.title = doc ? `${titleOf(doc)} — Nord Write` : 'Nord Write';
  }
  function renderEditor(preserveSelection = false) {
    const doc = activeDocument();
    $('empty-state').hidden = !!doc; $('editor').hidden = !doc;
    if (doc) {
      const body = $('document-body'); const start = body.selectionStart; const end = body.selectionEnd;
      if ($('document-title').value !== doc.title) $('document-title').value = doc.title;
      if (body.value !== doc.body) body.value = doc.body;
      body.disabled = state.deleting; $('document-title').disabled = state.deleting;
      if (preserveSelection && document.activeElement === body) body.setSelectionRange(Math.min(start, body.value.length), Math.min(end, body.value.length));
    }
    renderChrome();
  }
  function selectDocument(key) {
    const doc = state.documents.get(key);
    if (!doc || doc.scope !== state.scope || doc.deleted_at) return;
    state.active = key; preference.set(`active:${state.scope}`, doc.id); renderEditor();
    if (window.innerWidth <= 760) setFocusMode(true);
  }
  async function switchScope(scope) {
    if (scope !== 'local' && scope !== currentAccountScope()) return;
    await finishDeviceWrites(); await loadScope(scope);
    state.scope = scope; state.active = null;
    const preferred = preference.get(`active:${scope}`);
    const docs = visibleDocuments(); const doc = docs.find(item => item.id === preferred) || docs[0];
    if (doc) state.active = doc.key;
    preference.set('scope', scope === 'local' ? 'local' : 'cloud'); renderEditor();
  }
  function makeDraft(scope, title = '', body = '') {
    const id = uuid(); const now = new Date().toISOString();
    return { id, key: keyFor(scope, id), scope, title, body, revision: 0, dirty: scope !== 'local',
      updated_at: now, local_updated_at: now, deleted_at: null, conflict: null, _edit: 0 };
  }
  async function newDocument() {
    if (state.storageFailed) { toast('Device storage is unavailable. Export your draft before continuing.'); return; }
    const doc = makeDraft(state.scope);
    try { await persist(doc); selectDocument(doc.key); $('document-title').focus(); scheduleSync(doc, 800); }
    catch { /* The storage banner explains how to preserve work. */ }
  }
  function edited() {
    const doc = activeDocument(); if (!doc || state.deleting) return;
    doc.title = $('document-title').value; doc.body = $('document-body').value;
    doc.local_updated_at = new Date().toISOString(); doc._edit += 1;
    if (isCloud(doc)) doc.dirty = true;
    delete doc.sync_error;
    persist(doc).then(() => scheduleSync(doc, 900)).catch(() => {});
    renderChrome();
  }
  class ApiError extends Error {
    constructor(message, status, payload) { super(message); this.status = status; this.payload = payload; this.code = payload?.error?.code; }
  }
  function accountChanged(expectedAccount) {
    if (expectedAccount && state.account?.id !== expectedAccount) return;
    state.needsSignin = true;
    renderChrome();
    toast('The account changed in another window. Your draft is saved on this device. Sign in again to sync.', 8500);
  }
  async function api(path, { method = 'GET', body, retryCsrf = true, expectedAccount = null } = {}) {
    const headers = { Accept: 'application/json' };
    if (expectedAccount) headers['X-Nord-Account'] = expectedAccount;
    if (method !== 'GET') headers['X-CSRF-Token'] = state.csrf || '';
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    let response;
    try {
      response = await fetch(`/api/v1${path}`, { method, headers, credentials: 'same-origin',
        cache: 'no-store', ...(body !== undefined ? { body: JSON.stringify(body) } : {}) });
    } catch {
      state.networkDown = true; renderStatus();
      throw new ApiError('The account service is unavailable. Your device drafts are safe.', 0);
    }
    state.networkDown = false;
    const payload = response.status === 204 ? null : await response.json();
    if (!response.ok) {
      if (response.status === 403 && payload?.error?.code === 'csrf_failed' && retryCsrf) {
        const session = await api('/session', { retryCsrf: false }); state.csrf = session.csrf_token;
        if (expectedAccount && session.account?.id !== expectedAccount) {
          accountChanged(expectedAccount);
          throw new ApiError('Sign in again to continue syncing this account’s documents.', 409, { error: { code: 'account_changed' } });
        }
        return api(path, { method, body, retryCsrf: false, expectedAccount });
      }
      if (['account_changed', 'session_changed'].includes(payload?.error?.code)) accountChanged(expectedAccount);
      throw new ApiError(payload?.error?.message || 'This request could not be completed.', response.status, payload);
    }
    return payload;
  }
  function canSync(doc) {
    return isCloud(doc) && doc.scope === currentAccountScope() && !state.needsSignin && !state.offlineProfile && !state.storageFailed && !doc.conflict;
  }
  function scheduleSync(doc, delay = 0) {
    if (!canSync(doc) || !doc.dirty) return;
    clearTimeout(state.timers.get(doc.key));
    state.timers.set(doc.key, setTimeout(() => {
      state.timers.delete(doc.key); syncDocument(doc).catch(error => console.error('Document sync failed.', error));
    }, delay));
  }
  async function acknowledge(doc, snapshot, remote) {
    if (doc.id !== snapshot.id) return; // This window may have recovered a separate local branch.
    const changedDuringSave = doc._edit !== snapshot._edit;
    doc.revision = remote.revision; doc.updated_at = remote.updated_at;
    doc.dirty = changedDuringSave; doc.conflict = null; delete doc.sync_error;
    if (!changedDuringSave) { doc.title = remote.title; doc.body = remote.body; }
    await persist(doc);
    if (doc.key === state.active) renderEditor(true); else renderChrome();
  }
  async function syncDocument(doc) {
    if (!canSync(doc) || !doc.dirty) return;
    if (state.docSyncing.has(doc)) return state.docSyncing.get(doc);
    const syncKey = doc.key;
    const task = (async () => {
      await finishDeviceWrites();
      if (!canSync(doc) || !doc.dirty) return;
      const snapshot = copyOf(doc);
      try {
        const remote = snapshot.revision === 0
          ? await api('/documents', { method: 'POST', expectedAccount: snapshot.scope.slice(8), body: { id: snapshot.id, title: titleOf(snapshot), body: snapshot.body } })
          : await api(`/documents/${snapshot.id}`, { method: 'PUT', expectedAccount: snapshot.scope.slice(8), body: { base_revision: snapshot.revision, title: titleOf(snapshot), body: snapshot.body } });
        await acknowledge(doc, snapshot, remote);
      } catch (error) {
        if (doc.id !== snapshot.id) return;
        if (error.status === 409 && error.payload?.document) {
          const remote = error.payload.document;
          // A response may have been lost after the server committed the same draft.
          if (!remote.deleted_at && remote.title === titleOf(snapshot) && remote.body === snapshot.body) {
            await acknowledge(doc, snapshot, remote);
          } else {
            doc.conflict = remote; await persist(doc);
            if (doc.key === state.active) toast('Another session changed this document. Review both versions when you’re ready.');
          }
        } else if ((error.status === 401 || ['account_changed', 'session_changed'].includes(error.code)) && doc.scope === currentAccountScope()) {
          state.needsSignin = true; toast('Your cloud session ended. Your draft is saved on this device. Sign in to sync.');
        } else if (error.status) {
          doc.sync_error = `Saved on device · ${error.message}`; await persist(doc);
          toast(error.message);
        }
      }
    })();
    state.syncing.set(syncKey, task); state.docSyncing.set(doc, task); renderStatus();
    try { await task; } finally {
      state.syncing.delete(syncKey); state.docSyncing.delete(doc); renderChrome();
      if (canSync(doc) && doc.dirty && !doc.sync_error && !state.networkDown) scheduleSync(doc, 1200);
    }
  }
  function fromRemote(remote, scope) {
    return { ...remote, key: keyFor(scope, remote.id), scope, dirty: false, conflict: null,
      local_updated_at: remote.updated_at, _edit: 0, storage_token: state.documents.get(keyFor(scope, remote.id))?.storage_token };
  }
  async function refreshCloud() {
    if (!state.account || state.needsSignin || state.offlineProfile || state.storageFailed) return;
    if (state.refresh?.epoch === state.epoch) return state.refresh.task;
    const epoch = state.epoch; const scope = currentAccountScope();
    const task = (async () => {
      try {
        const result = await api('/documents', { expectedAccount: scope.slice(8) });
        if (state.epoch !== epoch) return;
        for (const summary of result.documents) {
          if (state.epoch !== epoch) return;
          const key = keyFor(scope, summary.id); const cached = state.documents.get(key);
          if (state.syncing.has(key)) continue;
          if (cached && cached.revision === summary.revision) continue;
          const remote = await api(`/documents/${summary.id}`, { expectedAccount: scope.slice(8) });
          if (state.epoch !== epoch) return;
          // Re-read after awaiting the network, because an edit may just have begun.
          const local = state.documents.get(key);
          if (state.syncing.has(key)) continue;
          if (local?.dirty || local?.conflict) {
            if (remote.revision !== local.revision) {
              if (!remote.deleted_at && remote.title === titleOf(local) && remote.body === local.body) {
                await acknowledge(local, copyOf(local), remote);
              } else { local.conflict = remote; await persist(local); }
            }
          } else {
            const next = fromRemote(remote, scope); await persist(next);
            if (key === state.active && remote.deleted_at) state.active = null;
          }
        }
        if (state.scope === scope && !state.active) {
          const doc = visibleDocuments()[0]; if (doc) state.active = doc.key;
        }
        renderEditor(true);
        for (const doc of state.documents.values()) if (doc.scope === scope && doc.dirty && !doc.sync_error) scheduleSync(doc, 0);
      } catch (error) {
        if ((error.status === 401 || ['account_changed', 'session_changed'].includes(error.code)) && state.epoch === epoch) { state.needsSignin = true; renderChrome(); }
      }
    })();
    state.refresh = { epoch, task };
    try { await task; } finally { if (state.refresh?.task === task) state.refresh = null; }
  }
  function authMode(create) {
    state.creatingAccount = create;
    $('display-name-label').hidden = !create; $('display-name').required = create;
    $('password-hint').hidden = !create; $('password').minLength = create ? 12 : 1;
    $('password').autocomplete = create ? 'new-password' : 'current-password';
    $('sign-in-tab').classList.toggle('selected', !create); $('create-account-tab').classList.toggle('selected', create);
    $('sign-in-tab').setAttribute('aria-pressed', String(!create)); $('create-account-tab').setAttribute('aria-pressed', String(create));
    $('submit-account').textContent = create ? 'Create account' : 'Sign in'; showError('auth-error', '');
  }
  function showAccount() {
    const signedIn = !!state.account && !state.needsSignin;
    $('account-form').hidden = signedIn; document.querySelector('.auth-tabs').hidden = signedIn;
    $('signed-in-account').hidden = !signedIn;
    $('lock-account').hidden = !state.account || !state.needsSignin;
    $('account-title').textContent = signedIn ? 'A home for your writing.' : state.needsSignin ? 'Welcome back.' : 'Your words, anywhere.';
    $('account-intro').textContent = signedIn
      ? state.offlineProfile ? 'You’re writing with a saved profile. Reconnect to sync with Nord Cloud.' : 'Your Nord Account is connected to this preview.'
      : 'Sign in to keep selected documents in Nord Cloud. Your device drafts stay yours.';
    if (signedIn) $('signed-in-detail').textContent = `${state.offlineProfile ? 'Saved profile' : 'Signed in as'} ${state.account.display_name} · ${state.account.email}`;
    authMode(false); $('password').value = ''; openDialog('account-dialog');
  }
  async function authenticate(event) {
    event.preventDefault(); if (state.authBusy) return;
    state.authBusy = true; $('submit-account').disabled = true; showError('auth-error', '');
    try {
      if (!state.csrf) { const session = await api('/session'); state.csrf = session.csrf_token; }
      await finishDeviceWrites();
      const result = await api(state.creatingAccount ? '/accounts' : '/session', { method: 'POST', body: {
        email: $('email').value, password: $('password').value,
        ...(state.creatingAccount ? { display_name: $('display-name').value } : {})
      } });
      state.epoch += 1; state.account = result.account; state.csrf = result.csrf_token; state.needsSignin = false; state.offlineProfile = false;
      preference.set('last-account', JSON.stringify(result.account));
      preference.set('signed-out', '0'); $('password').value = ''; $('account-dialog').close();
      await switchScope(currentAccountScope()); await refreshCloud();
      toast(`Welcome, ${state.account.display_name}. Your device drafts stay on this device.`);
    } catch (error) { showError('auth-error', error.message); }
    finally { state.authBusy = false; $('submit-account').disabled = false; }
  }
  async function signOut() {
    $('sign-out').disabled = true;
    try {
      await finishDeviceWrites();
      // Lock the account view immediately, even if the service is offline.
      preference.set('signed-out', '1'); state.epoch += 1;
      for (const timer of state.timers.values()) clearTimeout(timer); state.timers.clear();
      const oldScope = currentAccountScope();
      state.account = null; state.needsSignin = false; state.offlineProfile = false;
      await switchScope('local'); $('account-dialog').close();
      let revoked = false;
      try {
        await api('/session', { method: 'DELETE', expectedAccount: oldScope?.slice(8) });
        const session = await api('/session'); state.csrf = session.csrf_token; revoked = true;
      } catch { /* The local lock persists until a future successful login. */ }
      if (oldScope) for (const [key, doc] of state.documents) if (doc.scope === oldScope && !state.syncing.has(key)) state.documents.delete(key);
      toast(revoked ? 'Signed out. Your device drafts are still here.' : 'Cloud documents are hidden on this device. Reconnect to finish signing out.', 7000);
    } catch (error) { showError('auth-error', error.message); }
    finally { $('sign-out').disabled = false; renderChrome(); }
  }
  async function cloudCopy() {
    const source = activeDocument(); if (!source || isCloud(source)) return;
    if (!state.account || state.needsSignin) { showAccount(); toast('Sign in, then choose Save to cloud on your device draft.'); return; }
    try {
      await finishDeviceWrites();
      const doc = makeDraft(currentAccountScope(), source.title, source.body); await persist(doc);
      await switchScope(doc.scope); selectDocument(doc.key); scheduleSync(doc, 0);
      toast('Your cloud copy is saved on this device and waiting to sync. The original device draft is still here.');
    } catch { /* Device storage errors are shown in the main view. */ }
  }
  function exportDocument(doc = activeDocument()) {
    if (!doc) return;
    const blob = new Blob([doc.body], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob); const anchor = document.createElement('a');
    anchor.href = url; anchor.download = `${titleOf(doc).replace(/[<>:"/\\|?*\u0000-\u001f]/g, '-').slice(0, 120)}.md`;
    document.body.append(anchor); anchor.click(); anchor.remove(); setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
  function reviewConflict() {
    const doc = activeDocument(); if (!doc?.conflict) return;
    $('local-version').value = `${titleOf(doc)}\n\n${doc.body}`;
    $('cloud-version').value = doc.conflict.deleted_at ? 'This document was deleted in another session.' : `${doc.conflict.title}\n\n${doc.conflict.body}`;
    $('use-cloud').textContent = doc.conflict.deleted_at ? 'Keep my draft on this device' : 'Use cloud version · keep my draft on this device';
    showError('conflict-error', ''); openDialog('conflict-dialog');
  }
  async function resolveConflict(keepCloudCopy) {
    const doc = activeDocument(); if (!doc?.conflict) return;
    $('keep-copy').disabled = true; $('use-cloud').disabled = true;
    try {
      await finishDeviceWrites();
      const remote = copyOf(doc.conflict);
      const recovered = makeDraft(keepCloudCopy ? doc.scope : 'local', `${titleOf(doc).slice(0, 175)} (recovered)`, doc.body);
      // Save the recovery copy before replacing the conflicted object.
      await persist(recovered);
      const accepted = fromRemote(remote, doc.scope); await persist(accepted);
      $('conflict-dialog').close();
      if (keepCloudCopy || remote.deleted_at) {
        if (state.scope !== recovered.scope) await switchScope(recovered.scope);
        selectDocument(recovered.key); scheduleSync(recovered, 0);
      } else selectDocument(accepted.key);
      toast(keepCloudCopy ? 'Your draft is a separate cloud document. Both versions are preserved.' : 'Your draft was kept under On this device. The cloud version is preserved.');
    } catch (error) { showError('conflict-error', error.message); }
    finally { $('keep-copy').disabled = false; $('use-cloud').disabled = false; renderEditor(); }
  }
  function askDelete() {
    const doc = activeDocument(); if (!doc) return;
    $('delete-description').textContent = isCloud(doc)
      ? `“${titleOf(doc)}” will be removed from your cloud document list and the other sessions using this account. Export a copy first if you want to keep it.`
      : `“${titleOf(doc)}” will be removed from this browser. Export a copy first if you want to keep it.`;
    showError('delete-error', ''); openDialog('delete-dialog');
  }
  async function deleteDocument() {
    const doc = activeDocument(); if (!doc || state.deleting) return;
    state.deleting = true; $('confirm-delete').disabled = true; renderEditor();
    try {
      await finishDeviceWrites();
      if (isCloud(doc)) {
        if (doc.dirty || doc.conflict || state.syncing.has(doc.key)) throw new Error('Let this document finish syncing before deleting it.');
        const remote = await api(`/documents/${doc.id}`, { method: 'DELETE', expectedAccount: doc.scope.slice(8), body: { base_revision: doc.revision } });
        await persist(fromRemote(remote, doc.scope));
      } else await removeLocal(doc);
      state.active = null; const next = visibleDocuments()[0]; if (next) state.active = next.key;
      $('delete-dialog').close(); toast('Document deleted.');
    } catch (error) {
      if (error.status === 409 && error.payload?.document) { doc.conflict = error.payload.document; await persist(doc); }
      showError('delete-error', error.message);
    } finally { state.deleting = false; $('confirm-delete').disabled = false; renderEditor(); }
  }
  function setFocusMode(on) {
    document.body.classList.toggle('focus-mode', on);
    $('toggle-sidebar').setAttribute('aria-label', on ? 'Show document list' : 'Hide document list');
    $('toggle-sidebar').setAttribute('aria-expanded', String(!on)); preference.set('focus', on ? '1' : '0');
  }
  async function saveNow() {
    const doc = activeDocument(); if (!doc) return;
    try { await persist(doc); if (isCloud(doc)) { delete doc.sync_error; await syncDocument(doc); } }
    catch { /* The storage banner remains visible. */ }
  }
  async function initialize() {
    setFocusMode(preference.get('focus') === '1' || window.innerWidth <= 760);
    try { state.db = await openDatabase(); await loadScope('local'); }
    catch (error) { storageFailure(error); }
    try {
      const session = await api('/session'); state.csrf = session.csrf_token;
      if (preference.get('signed-out') === '1') {
        if (session.account) {
          try { await api('/session', { method: 'DELETE' }); const fresh = await api('/session'); state.csrf = fresh.csrf_token; }
          catch { /* The account view remains locked on this device. */ }
        }
      } else {
        state.account = session.account;
        if (session.account) preference.set('last-account', JSON.stringify(session.account));
      }
    } catch {
      // Only public account metadata is cached, never passwords or session tokens.
      // A successful server session read always takes precedence over this hint.
      if (preference.get('signed-out') !== '1') {
        try {
          const cached = JSON.parse(preference.get('last-account'));
          if (cached && typeof cached.id === 'string' && typeof cached.email === 'string' && typeof cached.display_name === 'string') {
            state.account = cached; state.offlineProfile = true;
          }
        } catch { /* No cached identity. */ }
      }
    }
    try { await switchScope(state.account && preference.get('scope') === 'cloud' ? currentAccountScope() : 'local'); }
    catch (error) { storageFailure(error); renderEditor(); }
    if (state.account) { await loadScope(currentAccountScope()); refreshCloud(); }
    if ('serviceWorker' in navigator) navigator.serviceWorker.register('/service-worker.js').catch(() => {});
  }

  async function reconnectProfile() {
    if (!state.offlineProfile || !state.account || state.needsSignin || preference.get('signed-out') === '1') return;
    const expected = state.account.id; const epoch = state.epoch;
    try {
      const session = await api('/session');
      if (state.epoch !== epoch || preference.get('signed-out') === '1') return;
      state.csrf = session.csrf_token;
      if (session.account?.id !== expected) { accountChanged(expected); return; }
      state.account = session.account; state.offlineProfile = false;
      preference.set('last-account', JSON.stringify(session.account));
      for (const doc of state.documents.values()) scheduleSync(doc, 0);
      refreshCloud(); renderChrome();
    } catch { /* Cached writing stays available until a session can be verified. */ }
  }

  $('new-document').addEventListener('click', newDocument); $('start-writing').addEventListener('click', newDocument);
  $('document-title').addEventListener('input', edited); $('document-body').addEventListener('input', edited);
  $('search').addEventListener('input', renderList);
  $('local-scope').addEventListener('click', () => switchScope('local').catch(storageFailure));
  $('cloud-scope').addEventListener('click', () => {
    if (!state.account || state.needsSignin) showAccount();
    else switchScope(currentAccountScope()).then(refreshCloud).catch(storageFailure);
  });
  $('account-button').addEventListener('click', showAccount);
  $('sign-in-tab').addEventListener('click', () => authMode(false)); $('create-account-tab').addEventListener('click', () => authMode(true));
  $('account-form').addEventListener('submit', authenticate); $('sign-out').addEventListener('click', signOut);
  $('lock-account').addEventListener('click', signOut);
  $('cloud-copy').addEventListener('click', cloudCopy); $('export-document').addEventListener('click', () => exportDocument());
  $('toggle-sidebar').addEventListener('click', () => setFocusMode(!document.body.classList.contains('focus-mode')));
  $('review-conflict').addEventListener('click', reviewConflict); $('keep-copy').addEventListener('click', () => resolveConflict(true));
  $('use-cloud').addEventListener('click', () => resolveConflict(false)); $('download-conflict').addEventListener('click', () => exportDocument());
  $('delete-document').addEventListener('click', askDelete); $('confirm-delete').addEventListener('click', deleteDocument);
  $('shortcuts-button').addEventListener('click', () => openDialog('shortcuts-dialog'));
  document.querySelectorAll('[data-close-dialog]').forEach(button => button.addEventListener('click', () => $(button.dataset.closeDialog).close()));
  document.addEventListener('keydown', event => {
    if (!(event.ctrlKey || event.metaKey) || event.altKey || document.querySelector('dialog[open]')) return;
    const key = event.key.toLowerCase();
    if (key === 's' && !event.shiftKey) { event.preventDefault(); saveNow(); }
    else if (key === 'n' && !event.shiftKey) { event.preventDefault(); newDocument(); }
    else if (key === 'f' && event.shiftKey) { event.preventDefault(); setFocusMode(!document.body.classList.contains('focus-mode')); }
    else if (key === 'e' && event.shiftKey) { event.preventDefault(); exportDocument(); }
  });
  window.addEventListener('beforeunload', event => {
    if (state.pending.size || state.storageFailed) { event.preventDefault(); event.returnValue = ''; }
  });
  window.addEventListener('online', () => {
    state.networkDown = false;
    for (const doc of state.documents.values()) { delete doc.sync_error; scheduleSync(doc, 0); }
    reconnectProfile(); refreshCloud(); renderStatus();
  });
  window.addEventListener('offline', () => { state.networkDown = true; renderStatus(); });
  window.addEventListener('storage', event => {
    if (event.key === 'nord-write:signed-out' && event.newValue === '1') {
      state.epoch += 1; state.account = null; state.needsSignin = false; state.offlineProfile = false;
      for (const timer of state.timers.values()) clearTimeout(timer); state.timers.clear();
      state.scope = 'local'; state.active = null; renderEditor();
      switchScope('local').catch(storageFailure);
    } else if (event.key === 'nord-write:last-account' && state.account) {
      try { if (JSON.parse(event.newValue)?.id !== state.account.id) accountChanged(state.account.id); } catch { /* Ignore invalid public metadata. */ }
    }
  });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { reconnectProfile(); refreshCloud(); } });
  setInterval(() => {
    if (!document.hidden) { reconnectProfile(); refreshCloud(); }
    for (const doc of state.documents.values()) if (doc.dirty && !doc.sync_error) scheduleSync(doc, 0);
  }, 15000);
  initialize();
})();
