CREATE TABLE IF NOT EXISTS cloud_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    origin TEXT NOT NULL,
    account_id TEXT NOT NULL,
    email TEXT NOT NULL,
    session_token TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cloud_links (
    draft_id TEXT PRIMARY KEY REFERENCES drafts(id) ON DELETE CASCADE,
    origin TEXT NOT NULL,
    account_id TEXT NOT NULL,
    remote_id TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    synced_generation INTEGER NOT NULL DEFAULT 0,
    UNIQUE(origin, account_id, remote_id)
);
CREATE VIEW IF NOT EXISTS visible_drafts AS
    SELECT d.* FROM drafts AS d
    LEFT JOIN cloud_links AS l ON l.draft_id=d.id
    WHERE l.draft_id IS NULL OR EXISTS (
        SELECT 1 FROM cloud_state AS s WHERE s.origin=l.origin AND s.account_id=l.account_id
    );
