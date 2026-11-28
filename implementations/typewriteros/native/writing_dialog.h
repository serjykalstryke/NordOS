#pragma once

#include <ui/dialog_window.h>
#include <ui/keys.h>
#include <ui/window.h>

namespace nordwrite {

// Each sheet provides its own labeled dismissal action. Keep the toolkit's
// transient/modal behavior without duplicating the desktop window controls.
class WritingDialog : public cutefish::ui::DialogWindow {
public:
    WritingDialog(cutefish::ui::Window* parent, std::string title, double width)
        : DialogWindow(parent, std::move(title), width) {
        setCloseVisible(false);
        window()->addShortcut(cutefish::ui::NoModifier, cutefish::ui::key::Escape,
                              [this] { close(); });
    }
};
} // namespace nordwrite
