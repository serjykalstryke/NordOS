CREATE TABLE IF NOT EXISTS projects (
    id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL, kind TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS project_modules (
    project TEXT NOT NULL REFERENCES projects(id),
    key TEXT NOT NULL, title TEXT NOT NULL, visible INTEGER NOT NULL, position INTEGER NOT NULL,
    PRIMARY KEY(project,key)
);
CREATE TABLE IF NOT EXISTS placements (
    draft TEXT PRIMARY KEY REFERENCES drafts(id) ON DELETE CASCADE,
    project TEXT NOT NULL, module TEXT NOT NULL, position INTEGER NOT NULL,
    FOREIGN KEY(project,module) REFERENCES project_modules(project,key)
);
CREATE INDEX IF NOT EXISTS module_order ON placements(project,module,position);
CREATE TABLE IF NOT EXISTS view_styles (
    draft TEXT PRIMARY KEY REFERENCES drafts(id) ON DELETE CASCADE,
    font TEXT NOT NULL, size INTEGER NOT NULL, alignment INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_versions (
    number INTEGER PRIMARY KEY,
    draft TEXT NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
    title TEXT NOT NULL, body TEXT NOT NULL,
    saved_at INTEGER NOT NULL DEFAULT (unixepoch())
);
CREATE INDEX IF NOT EXISTS versions_for_draft ON draft_versions(draft,number DESC);
CREATE TRIGGER IF NOT EXISTS limit_versions AFTER INSERT ON draft_versions BEGIN
    DELETE FROM draft_versions WHERE draft=NEW.draft AND number NOT IN
        (SELECT number FROM draft_versions WHERE draft=NEW.draft ORDER BY number DESC LIMIT 20);
END;
CREATE TRIGGER IF NOT EXISTS checkpoint_writing BEFORE UPDATE OF title,body ON drafts
WHEN length(OLD.body)>0 AND (OLD.title<>NEW.title OR OLD.body<>NEW.body)
AND NOT EXISTS (SELECT 1 FROM draft_versions WHERE draft=OLD.id AND saved_at>unixepoch()-600)
BEGIN
    INSERT INTO draft_versions(draft,title,body) VALUES(OLD.id,OLD.title,OLD.body);
END;
