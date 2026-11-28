#pragma once

#include <filesystem>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

struct sqlite3;

namespace nordwrite {

struct Entry {
    std::string id, title;
    bool shared;
};

struct Draft {
    std::string id, title, body;
    long long generation;
    bool shared;
};

struct StaleDraft : std::runtime_error { using std::runtime_error::runtime_error; };
struct HiddenDraft : std::runtime_error { using std::runtime_error::runtime_error; };

struct Version { long long number; std::string title, date; };

class Library {
public:
    Library();
    const std::filesystem::path& path() const { return path_; }
    std::vector<Entry> list();
    Draft load(const std::string& id);
    Draft create(const std::string& title = "Untitled", const std::string& body = "");
    void save(Draft& draft);
    Draft recover(const Draft& original, const std::string& title, const std::string& body);
    std::vector<Version> versions(const std::string& id);
    void checkpoint(const std::string& id, long long generation);
    Draft readVersion(const std::string& id, long long number);
    void restore(const std::string& id, long long generation, long long number);
    void removeLocal(const std::string& id, long long generation);

private:
    friend class Projects;
    std::filesystem::path path_;
    std::unique_ptr<sqlite3, int(*)(sqlite3*)> db_;
};

} // namespace nordwrite
