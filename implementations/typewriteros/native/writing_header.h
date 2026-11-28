#pragma once
#include "workspace_controls.h"
#include <ui/window.h>
#include <ui/window_header.h>
#include <cstdlib>
#include <filesystem>

namespace nordwrite {

// Window placement belongs to the compositor. The native client owns the
// title and the three lifecycle requests exposed by the portable toolkit.
class WritingHeader : public ui::WindowHeader {
    class Controls : public ui::View {
    public:
        Controls(ui::Window& window, Appearance& appearance) : window_(window) {
            title_ = addChild<ui::Label>("Nord Write");
            title_->setTextAlignment(ui::Label::TextAlignment::Center);
            title_->setVerticallyCentered(true);
            minimize_ = addChild<WorkButton>(appearance, "Minimize");
            maximize_ = addChild<WorkButton>(appearance, "Maximize");
            close_ = addChild<WorkButton>(appearance, "Close");
            applySymbol(*minimize_, "Minimize");
            applySymbol(*maximize_, "Maximize");
            applySymbol(*close_, "Close");
            minimize_->onClicked = [this] { window_.minimize(); };
            maximize_->onClicked = [this] { window_.setMaximized(!window_.states().maximized); };
            close_->onClicked = [this] { if (window_.onCloseRequested) window_.onCloseRequested(); };
        }
    private:
        static void applySymbol(WorkButton& button, const std::string& action) {
            static const auto directory = []() -> std::filesystem::path {
                if (const char* path = std::getenv("NORD_WRITE_WINDOW_SYMBOLS"); path && *path)
                    return path;
                std::error_code error;
                auto executable = std::filesystem::read_symlink("/proc/self/exe", error);
                if (error) return "/usr/lib/nord-write/window-symbols";
                return executable.parent_path() / "window-symbols";
            }();
            button.setName(action);
            button.setToolTip(action);
            button.setIconFile((directory / (action + "Icon.svg")).string(), true, 16);
        }
        void layout() override {
            const double w = geometry().width, h = geometry().height;
            title_->setGeometry({108,0,std::max(1.,w-216),h});
            minimize_->setGeometry({w-104,3,29,h-6});
            maximize_->setGeometry({w-70,3,29,h-6});
            close_->setGeometry({w-36,3,29,h-6});
            const bool maximized = window_.states().maximized;
            if (maximized != maximizedShown_) {
                applySymbol(*maximize_, maximized ? "Restore" : "Maximize");
                maximizedShown_ = maximized;
            }
        }
        ui::Window& window_;
        bool maximizedShown_ = false;
        ui::Label* title_{};
        WorkButton *minimize_{}, *maximize_{}, *close_{};
    };
public:
    WritingHeader(ui::Window& window, Appearance& appearance) : ui::WindowHeader(31) {
        setCloseVisible(false);
        setMinimizeVisible(false);
        setMaximizeVisible(false);
        setContentUnderButtons(true);
        setContent<Controls>(window,appearance);
        // A compositor can change maximize state while keeping the same size.
        // Redo the header's layout even when there was no resize notification.
        auto previous = std::move(window.onStatesChanged);
        window.onStatesChanged = [&window, previous = std::move(previous)] {
            window.requestLayout();
            if (previous) previous();
        };
    }
};
} // namespace nordwrite
