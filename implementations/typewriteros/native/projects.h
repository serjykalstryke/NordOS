#pragma once
#include "library.h"

namespace nordwrite {

struct Project { std::string id, title, kind; };
struct Module { std::string key, title; bool visible; };
struct WritingPlace { std::string project, module; };
struct ViewStyle { std::string font = "Liberation Serif"; int size = 22; int alignment = 0; };

class Projects {
public:
    explicit Projects(Library& library);
    std::vector<Project> list() const;
    std::vector<Module> modules(const std::string& project) const;
    static std::vector<std::string> kinds();
    static std::vector<Module> preset(const std::string& kind);
    Project create(const std::string& title, const std::string& kind, const std::vector<Module>& modules);
    void configure(const std::string& project, const std::vector<Module>& modules);

    std::vector<Entry> writings(const std::string& project, const std::string& module) const;
    WritingPlace locate(const std::string& draft) const;
    Draft createWriting(const std::string& project, const std::string& module,
                        const std::string& title = "Untitled", const std::string& body = "");
    void relocateWriting(const std::string& draft, const std::string& project, const std::string& module);
    void moveWriting(const std::string& draft, int delta);
    ViewStyle viewStyle(const std::string& draft) const;
    void setViewStyle(const std::string& draft, const ViewStyle& style);
private:
    void writeModules(const std::string& project, const std::vector<Module>& modules);
    void place(const std::string& draft, const std::string& project, const std::string& module);
    Library& library_;
    sqlite3* db_;
};

} // namespace nordwrite
