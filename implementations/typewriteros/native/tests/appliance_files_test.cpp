#include "../appliance_io.h"
#undef NDEBUG
#include <cassert>
#include <cstdlib>
#include <fstream>
#include <sstream>
#include <sys/stat.h>
#include <sys/sysmacros.h>

namespace fs = std::filesystem;
using namespace nordwrite::appliance_io;

template <typename F> void refused(F operation) {
    try { operation(); }
    catch (const std::exception&) { return; }
    throw std::runtime_error("Unexpected file access");
}

int main() {
    auto pattern = (fs::temp_directory_path() / "nord-write-picker-XXXXXX").string();
    if (!mkdtemp(pattern.data())) throw std::runtime_error("Could not create a temporary directory.");
    const fs::path temp = fs::canonical(pattern);
    struct Cleanup {
        fs::path directory;
        ~Cleanup() { std::error_code error; fs::remove_all(directory, error); }
    } cleanup{temp};
    const Location docs{"Documents", temp / "Documents", {}};
    fs::create_directories(docs.path / "Stories");
    fs::create_directory(temp / "Outside");
    std::ofstream(temp / "Outside/private.md") << "private";
    writeText(docs, "Stories", "writer.md", "One winter morning.\n", {});
    assert(readText(docs, "Stories", "writer.md") == "One winter morning.\n");
    refused([&] { writeText(docs, "Stories", "writer.md", "unconfirmed", {}); });
    const auto replace = inspect(docs, "Stories", "writer.md");
    writeText(docs, "Stories", "writer.md", "Chapter two.", replace);
    refused([&] { writeText(docs, "Stories", "writer.md", "stale consent", replace); });
    assert(readText(docs, "Stories", "writer.md") == "Chapter two.");
    fs::create_directory_symlink(temp / "Outside", docs.path / "Alias");
    fs::create_symlink(temp / "Outside/private.md", docs.path / "lookup.md");
    refused([&] { readText(docs, "Alias", "private.md"); });
    refused([&] { readText(docs, {}, "lookup.md"); });
    refused([&] { readText(docs, "../Outside", "private.md"); });
    refused([&] { readText(docs, temp / "Outside", "private.md"); });
    refused([&] { writeText(docs, "Alias", "new.md", "text", {}); });
    refused([&] { writeText(docs, {}, "../Outside/private.md", "text", {}); });
    refused([&] { writeText(docs, {}, "lookup.md", "text", {}); });
    refused([&] { writeText(docs, {}, "run.sh", "text", {}); });
    refused([&] { writeText(docs, {}, "bad.txt", std::string("x\0y",3), {}); });
    std::ofstream(docs.path / "bad.txt") << static_cast<char>(0xff);
    refused([&] { readText(docs, {}, "bad.txt"); });
    auto big = docs.path / "big.txt";
    std::ofstream(big).put('x');
    fs::resize_file(big, 16 * 1024 * 1024 + 1);
    refused([&] { readText(docs, {}, "big.txt"); });

    // Synthetic kernel mountinfo/sysfs for one USB partition and one internal partition.
    auto mountParent = temp / "media/author";
    fs::create_directories(mountParent / "USB Story");
    fs::create_directories(mountParent / "System");
    auto block = temp / "sys/dev/block";
    fs::create_directories(block);
    auto disk = temp / "sys/devices/usb/disk";
    fs::create_directories(disk / "part");
    std::ofstream(disk / "removable") << "1";
    fs::create_directory_symlink(disk / "part", block / "8:17");
    auto ssd = temp / "sys/devices/nvme/disk";
    fs::create_directories(ssd / "part");
    std::ofstream(ssd / "removable") << "0";
    fs::create_directory_symlink(ssd / "part", block / "259:1");
    std::stringstream mounts;
    mounts << "42 1 8:17 / " << mountParent.string() << "/USB\\040Story rw - vfat /dev/sdb1 rw\n";
    mounts << "43 1 259:1 / " << mountParent.string() << "/System rw - ext4 /dev/nvme0n1p1 rw\n";
    auto drives = mediaLocations(mounts, {mountParent}, block);
    assert(drives.size() == 1 && drives[0].name == "USB Story");
    // Removing a mounted device must not redirect I/O into its bare mount directory.
    refused([&] { writeText(drives[0], {}, "missing-drive.txt", "text", {}); });
    struct stat actual{};
    assert(stat(drives[0].path.c_str(), &actual) == 0);
    drives[0].device = actual.st_dev;
    writeText(drives[0], {}, "on-usb.md", "Portable", {});
    assert(readText(drives[0], {}, "on-usb.md") == "Portable");
}
