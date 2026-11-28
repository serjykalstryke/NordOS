#pragma once

#include <filesystem>
#include <functional>
#include <memory>
#include <string>

namespace cutefish::ui { class Window; }

namespace nordwrite {
class Appearance;

class CloudPanel {
public:
    CloudPanel(cutefish::ui::Window& parent, Appearance&, std::filesystem::path database,
               std::function<bool()> flush, std::function<std::string()> currentDraftId,
               std::function<void()> refresh);
    ~CloudPanel();
    void show();

private:
    struct State;
    std::unique_ptr<State> state_;
};

} // namespace nordwrite
