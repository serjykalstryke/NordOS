#pragma once

#include <filesystem>
#include <istream>
#include <optional>
#include <string>
#include <sys/stat.h>
#include <vector>

namespace nordwrite::appliance_io {

struct Location {
    std::string name;
    std::filesystem::path path;
    std::optional<dev_t> device;
};
std::vector<Location> mediaLocations(std::istream& mountInfo, const std::vector<std::filesystem::path>& parents,
                                     const std::filesystem::path& sysBlock);
std::optional<struct stat> inspect(const Location& root, const std::filesystem::path& folder,
                                   const std::string& name);
std::string readText(const Location& root, const std::filesystem::path& folder, const std::string& name);
void writeText(const Location& root, const std::filesystem::path& folder, const std::string& name,
               const std::string& bytes, const std::optional<struct stat>& confirmed);

} // namespace nordwrite::appliance_io
