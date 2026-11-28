#include "library.h"
#include "schema.h"
#include "database.h"

#include <base/uuid.h>
#include <sqlite3.h>

#include <cstdlib>
#include <fcntl.h>
#include <system_error>
#include <sys/stat.h>
#include <unistd.h>

namespace nordwrite {
namespace fs = std::filesystem;

namespace {

fs::path dataDirectory() {
    if (const char* data = std::getenv("XDG_DATA_HOME"); data && fs::path(data).is_absolute())
        return fs::path(data) / "nord-write";
    if (const char* home = std::getenv("HOME"); home && fs::path(home).is_absolute())
        return fs::path(home) / ".local/share/nord-write";
    throw std::runtime_error("Cannot locate your home directory.");
}


} // namespace

Library::Library() : path_(dataDirectory() / "library.sqlite3"), db_(nullptr, sqlite3_close) {
    fs::create_directories(path_.parent_path());
    fs::permissions(path_.parent_path(), fs::perms::owner_all);
    const int fd = open(path_.c_str(), O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0) throw std::system_error(errno, std::generic_category(), "Open the draft library");
    const int permissionError = fchmod(fd, 0600) < 0 ? errno : 0;
    close(fd);
    if (permissionError)
        throw std::system_error(permissionError, std::generic_category(), "Protect the draft library");
    sqlite3* raw = nullptr;
    const int result = sqlite3_open_v2(path_.c_str(), &raw, SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOFOLLOW, nullptr);
    db_.reset(raw);
    if (result != SQLITE_OK) throw std::runtime_error(sqlite3_errmsg(raw));
    sqlite3_busy_timeout(raw, 1500);
    execute(raw, "PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL; BEGIN IMMEDIATE");
    Statement version(raw, "PRAGMA user_version");
    if (!version.next() || version.number(0) > 2)
        throw std::runtime_error("This library needs a newer version of Nord Write.");
    version.next();
    execute(raw, schema);
    execute(raw, "PRAGMA user_version=2; COMMIT");
}

std::vector<Entry> Library::list() {
    Statement query(db_.get(), R"SQL(
        SELECT d.id, d.title, l.draft_id IS NOT NULL FROM visible_drafts d
        LEFT JOIN cloud_links l ON l.draft_id=d.id ORDER BY d.updated_at DESC, d.id
    )SQL");
    std::vector<Entry> entries;
    while (query.next()) entries.push_back({query.text(0), query.text(1), query.number(2) != 0});
    return entries;
}

Draft Library::load(const std::string& id) {
    Statement query(db_.get(), R"SQL(
        SELECT d.id,d.title,d.body,d.generation,l.draft_id IS NOT NULL FROM visible_drafts d
        LEFT JOIN cloud_links l ON l.draft_id=d.id WHERE d.id=?
    )SQL");
    query.bind(1, id);
    if (!query.next()) throw HiddenDraft("This draft is no longer in the active library.");
    return {query.text(0), query.text(1), query.text(2), query.number(3), query.number(4) != 0};
}

Draft Library::create(const std::string& title, const std::string& body) {
    Draft draft{cutefish::base::Uuid::generate().toString(), title, body, 1, false};
    if (draft.title.empty()) draft.title = "Untitled";
    Statement insert(db_.get(), "INSERT INTO drafts(id,title,body) VALUES(?,?,?)");
    insert.bind(1, draft.id);
    insert.bind(2, draft.title);
    insert.bind(3, draft.body);
    insert.next();
    return draft;
}

void Library::save(Draft& draft) {
    Statement update(db_.get(), R"SQL(
        UPDATE drafts SET title=?, body=?, generation=generation+1, updated_at=unixepoch()
        WHERE id=? AND generation=? AND id IN (SELECT id FROM visible_drafts)
    )SQL");
    if (draft.title.empty()) draft.title = "Untitled";
    update.bind(1, draft.title);
    update.bind(2, draft.body);
    update.bind(3, draft.id);
    update.bind(4, draft.generation);
    update.next();
    if (!sqlite3_changes(db_.get())) {
        load(draft.id); // Distinguish an account switch from concurrent edits.
        throw StaleDraft("Another copy of this draft has changed.");
    }
    ++draft.generation;
}


Draft Library::recover(const Draft& original, const std::string& title, const std::string& body) {
    Transaction tx(db_.get());
    Draft latest = load(original.id);
    Draft copy = create(title, body);
    if (latest.shared) {
        Statement link(db_.get(), R"SQL(INSERT INTO cloud_links(draft_id,origin,account_id,remote_id)
            SELECT ?,origin,account_id,? FROM cloud_links WHERE draft_id=?)SQL");
        link.bind(1, copy.id);
        link.bind(2, cutefish::base::Uuid::generate().toString());
        link.bind(3, original.id);
        link.next();
        copy.shared = true;
    }
    Statement placement(db_.get(), R"SQL(INSERT INTO placements(draft,project,module,position)
        SELECT ?,p.project,p.module,(SELECT max(q.position)+1 FROM placements q
            WHERE q.project=p.project AND q.module=p.module)
        FROM placements p WHERE p.draft=?)SQL");
    placement.bind(1, copy.id);
    placement.bind(2, original.id);
    placement.next();
    tx.commit();
    return copy;
}

std::vector<Version> Library::versions(const std::string& id) {
    Statement q(db_.get(), R"SQL(SELECT v.number,v.title,strftime('%Y-%m-%d %H:%M:%S',v.saved_at,'unixepoch','localtime')
        FROM draft_versions v JOIN visible_drafts d ON v.draft=d.id WHERE d.id=? ORDER BY v.number DESC)SQL");
    q.bind(1, id);
    std::vector<Version> result;
    while (q.next()) result.push_back({q.number(0), q.text(1), q.text(2)});
    return result;
}

void Library::checkpoint(const std::string& id, long long generation) {
    Statement q(db_.get(), R"SQL(INSERT INTO draft_versions(draft,title,body)
        SELECT id,title,body FROM visible_drafts WHERE id=? AND generation=?)SQL");
    q.bind(1, id);
    q.bind(2, generation);
    q.next();
    if (!sqlite3_changes(db_.get())) throw StaleDraft("Reopen the writing to see its latest changes.");
}

Draft Library::readVersion(const std::string& id, long long number) {
    Statement q(db_.get(), R"SQL(SELECT v.title,v.body,d.generation,l.draft_id IS NOT NULL
        FROM draft_versions v JOIN visible_drafts d ON v.draft=d.id
        LEFT JOIN cloud_links l ON l.draft_id=d.id WHERE d.id=? AND v.number=?)SQL");
    q.bind(1, id);
    q.bind(2, number);
    if (!q.next()) throw HiddenDraft("This version is no longer available.");
    return {id,q.text(0),q.text(1),q.number(2),q.number(3) != 0};
}

void Library::restore(const std::string& id, long long generation, long long number) {
    Transaction tx(db_.get());
    Draft version = readVersion(id,number);
    checkpoint(id,generation); // Keep the text displaced by Restore.
    save(version);
    tx.commit();
}
void Library::removeLocal(const std::string& id, long long generation) {
    Statement erase(db_.get(), R"SQL(
        DELETE FROM drafts WHERE id=? AND generation=? AND NOT EXISTS
        (SELECT 1 FROM cloud_links WHERE draft_id=drafts.id)
    )SQL");
    erase.bind(1, id);
    erase.bind(2, generation);
    erase.next();
    if (!sqlite3_changes(db_.get())) throw std::runtime_error("The draft changed or belongs to Nord Cloud.");
}
} // namespace nordwrite
