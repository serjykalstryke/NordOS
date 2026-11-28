#include "appliance_files.h"
#include "workspace_controls.h"
#include "appliance_io.h"

#include <base/paths.h>
#include <base/strings.h>
#include <base/uuid.h>
#include <ui/combo_box.h>
#include "writing_dialog.h"
#include <ui/label.h>
#include <ui/keys.h>
#include <ui/layout.h>
#include <ui/list_view.h>
#include <ui/text_field.h>
#include <ui/window.h>

#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <cstdio>
#include <dirent.h>
#include <fcntl.h>
#include <fstream>
#include <linux/fs.h>
#include <linux/openat2.h>
#include <optional>
#include <pwd.h>
#include <sstream>
#include <stdexcept>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <utility>
#include <vector>

namespace nordwrite {
namespace ui = cutefish::ui;
namespace fs = std::filesystem;
namespace base = cutefish::base;
namespace appliance_io {

struct FD {
    int value;
    explicit FD(int fd) : value(fd) {
        if (fd < 0) throw std::system_error(errno, std::generic_category(), "File access");
    }
    FD(FD&& other) noexcept : value(std::exchange(other.value, -1)) {}
    ~FD() { if (value >= 0) close(value); }
    FD(const FD&) = delete;
    FD& operator=(const FD&) = delete;
};

struct Item { std::string name; bool folder; };

class FileRows : public ui::ListView {
protected:
    bool keyPress(const ui::KeyEvent& event) override {
        if (!rowCount() || event.modifiers) return false;
        int row = 0;
        for (size_t i = 0; i < rowCount(); ++i)
            if (itemForRow(i) == window()->focusView()) { row = static_cast<int>(i); break; }
        const int last = static_cast<int>(rowCount()) - 1;
        const int page = std::max(1, static_cast<int>(geometry().height / rowHeight()));
        switch (event.key) {
        case ui::key::Home: row = 0; break;
        case ui::key::End: row = last; break;
        case ui::key::Up: --row; break;
        case ui::key::Down: ++row; break;
        case ui::key::PageUp: row -= page; break;
        case ui::key::PageDown: row += page; break;
        default: return false;
        }
        row = std::clamp(row, 0, last);
        scrollToRow(row);
        if (auto* item = itemForRow(row)) item->setFocus(ui::FocusReason::Keyboard);
        return true;
    }
};

bool filenameOK(const std::string& name) {
    return !name.empty() && name.front() != '.' && name.size() <= 255
        && name.find('/') == name.npos && base::strings::isValidUtf8(name)
        && std::none_of(name.begin(), name.end(), [](unsigned char c) { return c < 32 || c == 127; });
}
bool textName(const std::string& name) {
    const std::string suffix = base::strings::toAsciiLower(fs::path(name).extension().string());
    return suffix == ".txt" || suffix == ".md" || suffix == ".markdown";
}

fs::path mountPath(std::string raw) {
    // Linux mountinfo encodes space, tab, newline and backslash with octal.
    std::string out;
    for (size_t i = 0; i < raw.size(); ++i) {
        if (raw[i] == '\\' && i+3 < raw.size() && raw[i+1] >= '0' && raw[i+1] <= '7'
            && raw[i+2] >= '0' && raw[i+2] <= '7' && raw[i+3] >= '0' && raw[i+3] <= '7') {
            out.push_back(static_cast<char>((raw[i+1]-'0')*64 + (raw[i+2]-'0')*8 + raw[i+3]-'0'));
            i += 3;
        } else out.push_back(raw[i]);
    }
    return out;
}

bool removable(const fs::path& sysDevice) {
    std::error_code ec;
    fs::path current = fs::canonical(sysDevice, ec);
    if (ec) return false;
    while (current.has_relative_path()) {
        std::ifstream flag(current / "removable");
        char value{};
        if ((flag >> value) && value == '1') return true;
        auto subsystem = fs::read_symlink(current / "subsystem", ec);
        if (!ec && subsystem.filename() == "usb") return true;
        current = current.parent_path();
    }
    return false;
}

std::vector<Location> mediaLocations(std::istream& mounts, const std::vector<fs::path>& parents,
                                     const fs::path& sysBlock) {
    std::vector<Location> media;
    std::string line;
    while (std::getline(mounts, line)) {
        std::istringstream fields(line);
        std::string id, parent, device, root, raw;
        unsigned maj{}, min{};
        char extra{};
        if (!(fields >> id >> parent >> device >> root >> raw)
            || std::sscanf(device.c_str(), "%u:%u%c", &maj, &min, &extra) != 2) continue;
        const auto path = mountPath(raw);
        if (std::find(parents.begin(), parents.end(), path.parent_path()) == parents.end()
            || !filenameOK(path.filename().string()) || access(path.c_str(), R_OK | X_OK) != 0
            || !removable(sysBlock / device)) continue;
        media.push_back({path.filename().string(), path, makedev(maj, min)});
    }
    return media;
}

std::vector<Location> locations() {
    std::vector<Location> roots;
    const fs::path home(base::paths::home());
    auto docs = fs::path(base::paths::userDirectory(base::paths::UserDirectory::Documents)).lexically_normal();
    auto relative = docs.lexically_relative(home);
    if (relative.empty() || relative == "." || *relative.begin() == "..") docs = home / "Documents";
    if (access(docs.c_str(), R_OK | X_OK) == 0) roots.push_back({"Documents", docs, std::nullopt});
    if (auto* user = getpwuid(geteuid())) {
        std::ifstream mounts("/proc/self/mountinfo");
        auto drives = mediaLocations(mounts, {fs::path("/media") / user->pw_name,
                                              fs::path("/run/media") / user->pw_name}, "/sys/dev/block");
        roots.insert(roots.end(), drives.begin(), drives.end());
    }
    return roots;
}

FD rootDirectory(const Location& root) {
    // No component of the selected root may redirect to a different location.
    open_how options{.flags = O_RDONLY | O_CLOEXEC | O_DIRECTORY, .mode = 0, .resolve = RESOLVE_NO_SYMLINKS};
    FD fd(syscall(SYS_openat2, AT_FDCWD, root.path.c_str(), &options, sizeof(options)));
    struct stat status{};
    if (fstat(fd.value, &status) != 0 || (root.device && *root.device != status.st_dev))
        throw std::runtime_error("This drive has been disconnected. Refresh the available locations.");
    return fd;
}

FD within(const Location& root, const fs::path& relative, int flags) {
    auto baseDir = rootDirectory(root);
    open_how options{.flags = static_cast<unsigned>(flags | O_CLOEXEC | O_NOFOLLOW), .mode = 0,
                     .resolve = RESOLVE_BENEATH | RESOLVE_NO_XDEV | RESOLVE_NO_SYMLINKS};
    // Resolves from the approved directory descriptor, including through rename races.
    return FD(syscall(SYS_openat2, baseDir.value, relative.empty() ? "." : relative.c_str(),
                      &options, sizeof(options)));
}

std::vector<Item> listItems(const Location& root, const fs::path& folder) {
    auto dir = within(root, folder, O_RDONLY | O_DIRECTORY);
    FD copy(dup(dir.value));
    DIR* stream = fdopendir(copy.value);
    if (!stream) throw std::runtime_error("This folder could not be read.");
    copy.value = -1;
    auto finish = [](DIR* handle) { closedir(handle); };
    std::unique_ptr<DIR, decltype(finish)> entries(stream, finish);
    std::vector<Item> result;
    while (auto* entry = readdir(stream)) {
        std::string name = entry->d_name;
        if (!filenameOK(name)) continue;
        struct stat st{};
        if (fstatat(dir.value, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) != 0) continue;
        if (S_ISDIR(st.st_mode) || (S_ISREG(st.st_mode) && textName(name)))
            result.push_back({std::move(name), S_ISDIR(st.st_mode)});
    }
    std::sort(result.begin(), result.end(), [](const Item& a, const Item& b) {
        return a.folder != b.folder ? a.folder : a.name < b.name;
    });
    return result;
}

constexpr size_t textLimit = 16 * 1024 * 1024;
void checkText(const std::string& bytes) {
    if (bytes.size() > textLimit) throw std::runtime_error("Choose a text file of 16 MiB or less.");
    if (bytes.find('\0') != bytes.npos || !base::strings::isValidUtf8(bytes))
        throw std::runtime_error("Choose a UTF-8 Markdown or plain text file.");
}
std::string readText(const Location& root, const fs::path& folder, const std::string& name) {
    if (!filenameOK(name) || !textName(name)) throw std::runtime_error("Choose a Markdown or plain text file.");
    auto fd = within(root, folder / name, O_RDONLY | O_NONBLOCK);
    struct stat metadata{};
    if (fstat(fd.value, &metadata) != 0 || !S_ISREG(metadata.st_mode))
        throw std::runtime_error("Choose a regular text file.");
    if (metadata.st_size > static_cast<off_t>(textLimit)) throw std::runtime_error("File exceeds 16 MiB.");
    std::string bytes;
    char buf[16384];
    for (;;) {
        const auto count = read(fd.value, buf, sizeof(buf));
        if (!count) break;
        if (count < 0 && errno == EINTR) continue;
        if (count < 0) throw std::runtime_error("Could not read this file.");
        bytes.append(buf, static_cast<size_t>(count));
        if (bytes.size() > textLimit) throw std::runtime_error("File exceeds 16 MiB.");
    }
    checkText(bytes);
    return bytes;
}

std::optional<struct stat> existing(int directory, const std::string& name) {
    struct stat st{};
    if (!filenameOK(name) || !textName(name))
        throw std::runtime_error("Enter a file name ending in .md, .markdown or .txt.");
    if (fstatat(directory, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!S_ISREG(st.st_mode)) throw std::runtime_error("Choose a regular text file or a new name.");
        return st;
    }
    if (errno != ENOENT) throw std::runtime_error("Cannot inspect this file.");
    return {};
}

std::optional<struct stat> inspect(const Location& root, const fs::path& folder, const std::string& name) {
    auto dir = within(root, folder, O_RDONLY | O_DIRECTORY);
    return existing(dir.value, name);
}

void writeText(const Location& root, const fs::path& folder, const std::string& name,
               const std::string& bytes, const std::optional<struct stat>& confirmed) {
    checkText(bytes);
    auto dir = within(root, folder, O_RDONLY | O_DIRECTORY);
    auto now = existing(dir.value, name);
    if (now.has_value() != confirmed.has_value() ||
        (now && (now->st_dev != confirmed->st_dev || now->st_ino != confirmed->st_ino
                 || now->st_ctim.tv_sec != confirmed->st_ctim.tv_sec || now->st_ctim.tv_nsec != confirmed->st_ctim.tv_nsec)))
        throw std::runtime_error("The destination changed. Choose the file again.");
    const std::string temporary = ".nord-write-" + base::Uuid::generate().toString();
    FD fd(openat(dir.value, temporary.c_str(), O_CREAT | O_EXCL | O_WRONLY | O_CLOEXEC | O_NOFOLLOW, 0600));
    try {
        size_t offset = 0;
        while (offset < bytes.size()) {
            auto count = write(fd.value, bytes.data() + offset, bytes.size() - offset);
            if (count < 0 && errno == EINTR) continue;
            if (count <= 0) throw std::runtime_error("Could not write the complete file.");
            offset += static_cast<size_t>(count);
        }
        if (fsync(fd.value) != 0) throw std::runtime_error("Could not flush the file to this drive.");
        if (syscall(SYS_renameat2, dir.value, temporary.c_str(), dir.value, name.c_str(),
                    confirmed ? 0 : RENAME_NOREPLACE) != 0)
            throw std::runtime_error("Could not finish the export. Check the name and available space.");
    } catch (...) {
        unlinkat(dir.value, temporary.c_str(), 0);
        throw;
    }
    if (fsync(dir.value) != 0)
        throw std::runtime_error("File written. The drive did not confirm the directory update.");
}
} // namespace appliance_io

using namespace appliance_io;

struct ApplianceFiles::State {
    ui::Window& parent;
    Appearance& appearance;
    std::unique_ptr<ui::DialogWindow> panel;
    std::unique_ptr<ui::ConfirmDialog> confirm;
    Opened opened;
    Saved saved;
    std::string bytes;
    bool exporting = false;
    bool folderAvailable = false;
    std::vector<Location> roots;
    size_t rootIndex = 0;
    fs::path folder;
    std::vector<Item> items;
    ui::ComboBox* places{};
    WorkButton* up{};
    WorkButton* save{};
    ui::Label* breadcrumb{};
    ui::Label* feedback{};
    ui::TextField* filename{};
    ui::ListView* files{};

    State(ui::Window& window, Appearance& style) : parent(window), appearance(style) {}

    template<typename F> void handle(F action) {
        try { action(); }
        catch (const std::exception& e) { feedback->setText(e.what()); feedback->setVisible(true); }
    }

    void load(size_t root, fs::path directory) {
        auto next = listItems(roots.at(root), directory);
        rootIndex = root;
        folder = std::move(directory);
        items = std::move(next);
        places->setCurrentIndex(static_cast<int>(rootIndex));
        folderAvailable = true;
        std::string label = roots[rootIndex].name;
        if (!folder.empty()) label += " / " + folder.string();
        breadcrumb->setText(std::move(label));
        up->setEnabled(!folder.empty());
        if (save) save->setEnabled(true);
        files->setRowCount(items.size());
        files->reload();
        if (!items.empty()) files->scrollToRow(0);
        feedback->setText("This folder contains no Markdown or text files.");
        feedback->setVisible(items.empty());
    }

    void refresh() {
        roots = locations();
        rootIndex = 0;
        folder.clear();
        folderAvailable = false;
        std::vector<std::string> names;
        for (const auto& root : roots) names.push_back(root.name);
        places->setItems(std::move(names));
        places->setEnabled(!roots.empty());
        items.clear();
        files->setRowCount(0);
        up->setEnabled(false);
        if (save) save->setEnabled(false);
        breadcrumb->setText("");
        if (roots.empty()) {
            feedback->setText("No writing location is available. Connect a drive and refresh.");
            feedback->setVisible(true);
            return;
        }
        load(0, {});
    }

    void select(size_t i) {
        if (i >= items.size() || rootIndex >= roots.size()) return;
        Item item = items[i];
        if (item.folder) {
            load(rootIndex, folder / item.name);
        } else if (exporting) {
            filename->setText(item.name);
            filename->setFocus();
        } else {
            auto data = readText(roots[rootIndex], folder, item.name);
            opened(item.name, std::move(data));
            panel->close();
        }
    }

    void commit(const Location& root, const fs::path& directory, const std::string& name,
                std::optional<struct stat> known) {
        writeText(root, directory, name, bytes, known);
        saved(name);
        panel->close();
    }

    void submit() {
        if (!folderAvailable) return;
        const auto name = filename->text();
        const auto root = roots.at(rootIndex);
        auto known = inspect(root, folder, name);
        if (!known) { commit(root, folder, name, {}); return; }
        confirm = std::make_unique<ui::ConfirmDialog>(panel->window(), "Replace file?",
            "A file named “" + name + "” already exists in this folder.");
        confirm->setConfirmText("Replace file");
        confirm->setDestructive(true);
        confirm->onAccepted = [this, root, directory=folder, name, known] {
            handle([&] { commit(root, directory, name, known); });
        };
        confirm->show();
    }

    void show(std::string suggested) {
        confirm.reset();
        panel = std::make_unique<WritingDialog>(&parent, exporting ? "Export writing" : "Import writing", 456);
        auto* form = panel->setContent<ui::Column>();
        form->setSpacing(8);
        form->setMargins({8, 0, 8, 4});
        ui::LayoutHints fill{};
        fill.fillWidth = true;
        auto* locationsRow = form->addChild<ui::Row>();
        locationsRow->setSpacing(8);
        locationsRow->setLayoutHints(fill);
        places = locationsRow->addChild<WorkCombo>(appearance);
        places->setName("Location");
        places->setLayoutHints(fill);
        places->onActivated = [this](int i) {
            // A disconnected drive must never leave the previous folder as
            // the export target under a newly selected location label.
            folderAvailable = false;
            items.clear();
            files->setRowCount(0);
            up->setEnabled(false);
            if (save) save->setEnabled(false);
            breadcrumb->setText("");
            handle([&] { load(static_cast<size_t>(i), {}); });
        };
        auto* refreshButton = locationsRow->addChild<WorkButton>(appearance, "Refresh");
        refreshButton->onClicked = [this] { handle([&] { refresh(); }); };
        auto* pathRow = form->addChild<ui::Row>();
        pathRow->setSpacing(8);
        pathRow->setLayoutHints(fill);
        up = pathRow->addChild<WorkButton>(appearance, "Up");
        up->setToolTip("Open the enclosing folder");
        up->onClicked = [this] { handle([&] { load(rootIndex, folder.parent_path()); }); };
        breadcrumb = pathRow->addChild<ui::Label>();
        breadcrumb->setLayoutHints(fill);
        files = form->addChild<FileRows>();
        files->setName("Folder contents");
        auto listHints = fill;
        listHints.preferredHeight = 174;
        files->setLayoutHints(listHints);
        files->setRowHeight(32);
        files->createItem = [this] { return std::make_unique<WorkButton>(appearance, ""); };
        files->bindItem = [this](ui::View* view, size_t row) {
            auto* button = static_cast<WorkButton*>(view);
            const auto& item = items.at(row);
            const auto title = item.folder ? item.name + " /" : item.name;
            button->setText(title);
            button->setName(title);
            button->onClicked = [this, row] { handle([&] { select(row); }); };
        };
        filename = nullptr;
        save = nullptr;
        if (exporting) {
            form->addChild<ui::Label>("File name");
            filename = form->addChild<WorkField>(appearance);
            filename->setName("File name");
            filename->setLayoutHints(fill);
            filename->setText(filenameOK(suggested) && textName(suggested) ? suggested : "Writing.md");
            filename->onAccepted = [this] { handle([&] { submit(); }); };
        }
        feedback = form->addChild<ui::Label>();
        feedback->setLayoutHints(fill);
        feedback->setWrap(true);
        auto* actions = form->addChild<ui::Row>();
        actions->setSpacing(8);
        if (exporting) {
            save = actions->addChild<WorkButton>(appearance, "Export file");
            save->onClicked = filename->onAccepted;
        }
        auto* cancel = actions->addChild<WorkButton>(appearance, "Cancel");
        cancel->onClicked = [this] { panel->close(); };
        panel->onClosed = [this] { bytes.clear(); opened = {}; saved = {}; };
        handle([&] { refresh(); });
        panel->show();
    }
};

ApplianceFiles::ApplianceFiles(ui::Window& parent, Appearance& style) : state_(std::make_unique<State>(parent, style)) {}
ApplianceFiles::~ApplianceFiles() = default;
void ApplianceFiles::openText(Opened complete) {
    if (state_->panel && state_->panel->window()) return;
    state_->exporting = false;
    state_->opened = std::move(complete);
    state_->show("");
}
void ApplianceFiles::saveText(std::string suggestedName, std::string bytes, Saved complete) {
    if (state_->panel && state_->panel->window()) return;
    state_->exporting = true;
    state_->bytes = std::move(bytes);
    state_->saved = std::move(complete);
    state_->show(std::move(suggestedName));
}

} // namespace nordwrite
