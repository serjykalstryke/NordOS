#include "../projects.h"
#include <sqlite3.h>
#include <filesystem>
#include <cstdlib>
#include <iostream>
#include <algorithm>

namespace fs = std::filesystem;
using namespace nordwrite;

static void check(bool passed, const char* error) {
    if (!passed) throw std::runtime_error(error);
}
static void sql(const fs::path& path, const std::string& command) {
    sqlite3* db{};
    if (sqlite3_open(path.c_str(), &db) != SQLITE_OK) throw std::runtime_error("open test DB");
    const auto rc = sqlite3_exec(db, command.c_str(), nullptr, nullptr, nullptr);
    const std::string msg = sqlite3_errmsg(db);
    sqlite3_close(db);
    if (rc != SQLITE_OK) throw std::runtime_error(msg);
}
static Module& find(std::vector<Module>& modules, const std::string& key) {
    auto item = std::find_if(modules.begin(), modules.end(), [&](auto& m) {return m.key == key;});
    if (item == modules.end()) throw std::runtime_error("missing module");
    return *item;
}

int main() {
    char location[] = "/tmp/nord-write-library-XXXXXX";
    if (!mkdtemp(location) || setenv("XDG_DATA_HOME",location,1) != 0) return 1;
    const fs::path temp(location), db = temp / "nord-write/library.sqlite3";
    try {
        fs::create_directories(db.parent_path());
        sql(db, "CREATE TABLE drafts(id TEXT PRIMARY KEY,title TEXT NOT NULL,body TEXT NOT NULL,"
                "generation INTEGER NOT NULL DEFAULT 1,updated_at INTEGER NOT NULL DEFAULT (unixepoch()));"
                "INSERT INTO drafts(id,title,body) VALUES('old','Existing writing','Text from v1'); PRAGMA user_version=1;");
        std::string project, character, first, second;
        const std::string poem = "   By the firs\n\n\tA second stanza  \n";
        {
            Library library;
            Projects projects(library);
            check(projects.writings("inbox","writings").at(0).id=="old", "missing existing draft after upgrade");
            auto modules = Projects::preset("Poetry");
            check(find(modules,"writings").title=="Poems" && !find(modules,"characters").visible, "poetry defaults");
            find(modules,"characters").visible = true;
            project = projects.create("Snow lines","Poetry",modules).id;
            check(Projects::preset("Novel").at(0).title=="Manuscript", "novel defaults");
            character = projects.createWriting(project,"characters","Mara","A character record").id;
            first = projects.createWriting(project,"writings","One",poem).id;
            second = projects.createWriting(project,"writings","Two","Arrives first.").id;
            projects.moveWriting(second,-1);
            projects.setViewStyle(first,{"Liberation Mono",28,1});
            find(modules,"characters").visible = false;
            find(modules,"characters").title = "People";
            projects.configure(project,modules);
            check(library.load(character).body=="A character record","hiding removed data");
        }
        {
            Library library;
            Projects projects(library);
            auto modules = projects.modules(project);
            auto& people = find(modules,"characters");
            check(people.title=="People" && !people.visible,"hidden or renamed module not persisted");
            people.visible = true;
            projects.configure(project,modules);
            check(projects.writings(project,"characters").at(0).id==character, "reopened character missing");
            const auto list = projects.writings(project,"writings");
            check(list.size()==2 && list[0].id==second && list[1].id==first, "wrong writing order");
            auto original = library.load(first);
            check(original.body==poem,"poetic whitespace lost");
            auto style = projects.viewStyle(first);
            check(style.font=="Liberation Mono" && style.size==28 && style.alignment==1,"writing style lost");
            library.checkpoint(first,original.generation);
            auto versions = library.versions(first);
            check(versions.size()==1,"snapshot missing");
            auto revised = original;
            revised.body = "Another ending";
            library.save(revised);
            bool stale = false;
            try { library.restore(first,original.generation,versions.front().number); }
            catch (const StaleDraft&) { stale = true; }
            check(stale && library.load(first).body==revised.body,"stale restore");
            library.restore(first,revised.generation,versions.front().number);
            check(library.load(first).body==poem && library.versions(first).size()==2,"restore destroyed source");
            sql(db,"INSERT INTO cloud_state VALUES(1,'https://example.test','account','name@example.test','test');"
                   "INSERT INTO cloud_links VALUES('"+first+"','https://example.test','account','remote',1,1);");
            auto recovery = library.recover(original,"Recovered poem","A concurrent edit");
            check(recovery.shared && projects.locate(recovery.id).project==project,"recovery lost scope");
            sql(db,"DELETE FROM cloud_state;");
            check(library.versions(first).empty(),"signed-out versions exposed");
            bool hidden = false;
            try { library.recover(original,"Copy","private"); } catch(const HiddenDraft&) { hidden=true; }
            check(hidden,"signed-out account recovery permitted");
            check(projects.writings(project,"writings").size()==1,"signed-out writing exposed");
        }
        fs::remove_all(temp);
        std::cout << "Legacy library, presets, module retention, order, typography, whitespace, versions and account boundaries passed.\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << "\n";
        return 1;
    }
}
