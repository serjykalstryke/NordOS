#pragma once
#include "library.h"
#include <functional>

namespace cutefish::ui { class Window; }
namespace nordwrite {
class Appearance;
class VersionPanel {
public:
    VersionPanel(cutefish::ui::Window&, Appearance&, Library&, std::function<bool()> flush, std::function<void()> refresh);
    ~VersionPanel();
    void show(const std::string& draft);
private:
    struct State;
    std::unique_ptr<State> state_;
};
}
