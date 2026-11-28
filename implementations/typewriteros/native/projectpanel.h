#pragma once
#include "projects.h"
#include <functional>
#include <memory>

namespace cutefish::ui { class Window; }

namespace nordwrite {
class Appearance;
class ProjectPanel {
public:
    ProjectPanel(cutefish::ui::Window&, Appearance&, Projects&, std::function<bool()> flush,
                 std::function<void(const WritingPlace&)> select);
    ~ProjectPanel();
    void showNew();
    void showModules(const std::string& project);
private:
    struct State;
    std::unique_ptr<State> state_;
};
}
