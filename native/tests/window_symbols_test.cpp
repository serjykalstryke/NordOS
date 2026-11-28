#include "../writing_header.h"
#include <ui/application.h>
#include <ui/test_input.h>
#include <stdexcept>

using namespace nordwrite;

static ui::View* named(ui::View& view, const std::string& name) {
    if (view.name() == name) return &view;
    for (const auto& child : view.children()) {
        if (auto* found = named(*child, name)) return found;
    }
    return nullptr;
}

// Compare the centers only. A change in the material surrounding a button
// must not disguise an absent glyph or a stale maximize/restore symbol.
static std::vector<uint32_t> mark(ui::Window& window, const std::string& action) {
    auto frame = ui::TestInput::presentFrame(window);
    auto* view = named(*window.contentView(), action);
    if (!view || !view->isVisible()) throw std::runtime_error("Missing control: " + action);
    auto center = view->mapToWindow({view->geometry().width / 2, view->geometry().height / 2});
    int x = static_cast<int>(center.x * window.scale());
    int y = static_cast<int>(center.y * window.scale());
    int radius = static_cast<int>(7 * window.scale());
    std::vector<uint32_t> samples;
    for (int dy = -radius; dy <= radius; ++dy)
        for (int dx = -radius; dx <= radius; ++dx)
            samples.push_back(frame.pixel(x + dx, y + dy).argb());
    return samples;
}

int main(int argc, char** argv) {
    ui::Application app(argc, argv, ui::Application::Platform::Headless);
    ui::Window window;
    Appearance appearance(window);
    window.resize({400, 31});
    window.setContentView(std::make_unique<WritingHeader>(window, appearance));
    window.show();
    for (double scale : {1., 2.}) {
        window.setScale(scale);
        ui::TestInput::configure(window, 400, 31, {});
        auto maximize = mark(window, "Maximize");
        if (maximize == mark(window, "Minimize") || maximize == mark(window, "Close"))
            throw std::runtime_error("Window actions rendered with identical marks");
        ui::WindowStates maximized;
        maximized.maximized = true;
        ui::TestInput::configure(window, 400, 31, maximized);
        if (maximize == mark(window, "Restore"))
            throw std::runtime_error("Maximize did not switch to the restore glyph");
    }
}
