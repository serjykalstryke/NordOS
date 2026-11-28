#include "projects.h"
#include "database.h"
#include <base/strings.h>
#include <base/uuid.h>
#include <algorithm>
#include <set>

namespace nordwrite {
namespace {
const std::vector<Module> catalogue{
    {"writings","Writings",true}, {"outline","Outline",false}, {"characters","Characters",false},
    {"locations","Locations",false}, {"world","Worldbuilding",false}, {"timeline","Timeline",false},
    {"research","Research",false}, {"notes","Notes",true}, {"drafts","Drafts",false},
    {"collections","Collections",false}, {"inspiration","Inspiration",false}, {"sources","Sources",false}
};
void validateLabel(const std::string& label) {
    if (cutefish::base::strings::trimmed(label).empty() || label.size() > 800)
        throw std::runtime_error("Use a name between 1 and 200 characters.");
}
}

std::vector<std::string> Projects::kinds() {
    return {"Novel", "Short fiction", "Poetry", "Nonfiction", "Essays", "Freeform"};
}

std::vector<Module> Projects::preset(const std::string& kind) {
    auto result = catalogue;
    auto types = kinds();
    if (std::find(types.begin(), types.end(), kind) == types.end())
        throw std::runtime_error("Choose a project type.");
    const bool narrative = kind == "Novel" || kind == "Short fiction";
    if (narrative || kind == "Nonfiction") result.front().title = "Manuscript";
    if (kind == "Poetry") result.front().title = "Poems";
    for (auto& m : result) {
        if (m.key == "outline") m.visible = narrative || kind == "Nonfiction" || kind == "Essays";
        if (m.key == "characters" || m.key == "locations") m.visible = narrative;
        if (m.key == "research") m.visible = kind == "Nonfiction" || kind == "Essays" || kind == "Novel";
        if (m.key == "world" || m.key == "timeline") m.visible = kind == "Novel";
        if (m.key == "drafts") m.visible = narrative || kind == "Poetry" || kind == "Nonfiction";
        if (m.key == "sources") m.visible = kind == "Nonfiction" || kind == "Essays";
        if (m.key == "collections" || m.key == "inspiration") m.visible = kind == "Poetry";
    }
    return result;
}

Projects::Projects(Library& library) : library_(library), db_(library.db_.get()) {
    Transaction tx(db_);
    execute(db_, "INSERT OR IGNORE INTO projects VALUES('inbox','My writing','Freeform')");
    if (modules("inbox").empty()) writeModules("inbox", preset("Freeform"));
    tx.commit();
}

std::vector<Project> Projects::list() const {
    Statement q(db_, "SELECT id,title,kind FROM projects ORDER BY id <> 'inbox',title COLLATE NOCASE,id");
    std::vector<Project> result;
    while (q.next()) result.push_back({q.text(0),q.text(1),q.text(2)});
    return result;
}

std::vector<Module> Projects::modules(const std::string& project) const {
    Statement q(db_, "SELECT key,title,visible FROM project_modules WHERE project=? ORDER BY position,key");
    q.bind(1,project);
    std::vector<Module> result;
    while (q.next()) result.push_back({q.text(0),q.text(1),q.number(2)!=0});
    return result;
}

void Projects::writeModules(const std::string& project, const std::vector<Module>& modules) {
    if (modules.size() != catalogue.size() || std::none_of(modules.begin(), modules.end(), [](auto& m){return m.visible;}))
        throw std::runtime_error("Keep at least one module visible.");
    std::set<std::string> keys;
    long long index = 0;
    for (const auto& module : modules) {
        if (!keys.insert(module.key).second ||
            std::none_of(catalogue.begin(), catalogue.end(), [&](auto& m){return m.key==module.key;}))
            throw std::runtime_error("Unknown or repeated module.");
        validateLabel(module.title);
        Statement q(db_, R"SQL(INSERT INTO project_modules VALUES(?,?,?,?,?)
            ON CONFLICT(project,key) DO UPDATE SET title=excluded.title,visible=excluded.visible,position=excluded.position)SQL");
        q.bind(1,project); q.bind(2,module.key); q.bind(3,module.title);
        q.bind(4,static_cast<long long>(module.visible)); q.bind(5,index++); q.next();
    }
}

Project Projects::create(const std::string& title, const std::string& kind, const std::vector<Module>& modules) {
    validateLabel(title);
    auto types = kinds();
    if (std::find(types.begin(), types.end(), kind) == types.end()) throw std::runtime_error("Unknown project type.");
    Transaction tx(db_);
    Project project{cutefish::base::Uuid::generate().toString(), std::string(cutefish::base::strings::trimmed(title)), kind};
    Statement q(db_, "INSERT INTO projects VALUES(?,?,?)");
    q.bind(1,project.id); q.bind(2,project.title); q.bind(3,project.kind); q.next();
    writeModules(project.id, modules);
    tx.commit();
    return project;
}

void Projects::configure(const std::string& project, const std::vector<Module>& modules) {
    Transaction tx(db_);
    writeModules(project, modules);
    tx.commit();
}

std::vector<Entry> Projects::writings(const std::string& project, const std::string& module) const {
    // Older and newly downloaded drafts are immediately available in My writing.
    Statement q(db_, R"SQL(SELECT d.id,d.title,l.draft_id IS NOT NULL FROM visible_drafts d
        LEFT JOIN placements p ON p.draft=d.id LEFT JOIN cloud_links l ON l.draft_id=d.id
        WHERE coalesce(p.project,'inbox')=? AND coalesce(p.module,'writings')=?
        ORDER BY p.position IS NULL,p.position,d.updated_at DESC,d.id)SQL");
    q.bind(1,project); q.bind(2,module);
    std::vector<Entry> result;
    while (q.next()) result.push_back({q.text(0),q.text(1),q.number(2)!=0});
    return result;
}

WritingPlace Projects::locate(const std::string& draft) const {
    Statement q(db_, R"SQL(SELECT coalesce(p.project,'inbox'),coalesce(p.module,'writings')
        FROM visible_drafts d LEFT JOIN placements p ON p.draft=d.id WHERE d.id=?)SQL");
    q.bind(1,draft);
    if (!q.next()) throw HiddenDraft("This writing is unavailable in the active account.");
    return {q.text(0),q.text(1)};
}

void Projects::place(const std::string& draft, const std::string& project, const std::string& module) {
    Statement q(db_, R"SQL(INSERT INTO placements(draft,project,module,position)
        SELECT ?,?,?,coalesce(max(position),-1)+1 FROM placements WHERE project=? AND module=?
        ON CONFLICT(draft) DO UPDATE SET project=excluded.project,module=excluded.module,position=excluded.position)SQL");
    q.bind(1,draft); q.bind(2,project); q.bind(3,module); q.bind(4,project); q.bind(5,module); q.next();
}

Draft Projects::createWriting(const std::string& project, const std::string& module,
                              const std::string& title, const std::string& body) {
    Transaction tx(db_);
    Draft result = library_.create(title,body);
    place(result.id,project,module);
    tx.commit();
    return result;
}

void Projects::relocateWriting(const std::string& draft, const std::string& project, const std::string& module) {
    Transaction tx(db_);
    locate(draft);
    place(draft,project,module);
    tx.commit();
}

void Projects::moveWriting(const std::string& draft, int delta) {
    if (delta != -1 && delta != 1) throw std::runtime_error("Choose up or down.");
    Transaction tx(db_);
    const auto where = locate(draft);
    auto items = writings(where.project,where.module);
    auto current = std::find_if(items.begin(),items.end(),[&](auto& item){return item.id==draft;});
    if (current != items.end() && (delta < 0 ? current != items.begin() : current+1 != items.end())) {
        std::iter_swap(current,current+delta);
        // Materialize the order of legacy/incoming documents on the first explicit reorder.
        long long index = 0;
        for (const auto& item : items) {
            Statement q(db_, R"SQL(INSERT INTO placements VALUES(?,?,?,?) ON CONFLICT(draft)
                DO UPDATE SET position=excluded.position)SQL");
            q.bind(1,item.id); q.bind(2,where.project); q.bind(3,where.module); q.bind(4,index++); q.next();
        }
    }
    tx.commit();
}

ViewStyle Projects::viewStyle(const std::string& draft) const {
    Statement q(db_, R"SQL(SELECT font,size,alignment FROM view_styles s JOIN visible_drafts d
                           ON s.draft=d.id WHERE d.id=?)SQL");
    q.bind(1,draft);
    if (!q.next()) return {};
    return {q.text(0),static_cast<int>(q.number(1)),static_cast<int>(q.number(2))};
}

void Projects::setViewStyle(const std::string& draft, const ViewStyle& style) {
    if (style.size < 8 || style.size > 96 || style.alignment < 0 || style.alignment > 2)
        throw std::runtime_error("Unsupported writing view setting.");
    Transaction tx(db_);
    locate(draft);
    Statement q(db_, R"SQL(INSERT INTO view_styles VALUES(?,?,?,?) ON CONFLICT(draft)
        DO UPDATE SET font=excluded.font,size=excluded.size,alignment=excluded.alignment)SQL");
    q.bind(1,draft); q.bind(2,style.font); q.bind(3,style.size); q.bind(4,style.alignment); q.next();
    tx.commit();
}
} // namespace nordwrite
