#include "versions.h"
#include "workspace_controls.h"
#include <ui/combo_box.h>
#include "writing_dialog.h"
#include <ui/label.h>
#include <ui/layout.h>
#include <ui/text_area.h>
#include <ui/window.h>

namespace nordwrite {
namespace ui = cutefish::ui;

struct VersionPanel::State {
    ui::Window& window;
    Appearance& appearance;
    Library& library;
    std::function<bool()> flush;
    std::function<void()> refresh;
    std::unique_ptr<ui::DialogWindow> panel;
    std::string id;
    long long openedGeneration{};
    std::vector<Version> versions;
    ui::ComboBox* choices{};
    ui::TextArea* preview{};
    WorkButton* restore{};
    ui::Label* feedback{};

    void select(int choice) {
        if (choice < 0 || static_cast<size_t>(choice) >= versions.size()) return;
        try {
            auto saved = library.readVersion(id, versions[choice].number);
            preview->setText(saved.title + "\n\n" + saved.body);
            preview->setCursorPosition(0);
        } catch (const std::exception& e) {
            preview->setText({});
            feedback->setText(e.what());
            restore->setEnabled(false);
        }
    }
    void reload() {
        versions = library.versions(id);
        std::vector<std::string> labels;
        for (const auto& v : versions) labels.push_back(v.date + "   " + v.title);
        choices->setItems(std::move(labels));
        choices->setEnabled(!versions.empty());
        restore->setEnabled(!versions.empty());
        if (versions.empty()) preview->setText("Save a version to return to this text later.");
        else { choices->setCurrentIndex(0); select(0); }
    }
    void open(const std::string& draft) {
        if (draft.empty() || (panel && panel->window()) || !flush()) return;
        id = draft;
        panel = std::make_unique<WritingDialog>(&window,"Writing versions",480);
        auto* form = panel->setContent<ui::Column>();
        form->setSpacing(8);
        form->setMargins({6,0,6,6});
        const ui::LayoutHints full{.fillWidth=true};
        form->addChild<ui::Label>("Recent versions on this device");
        choices = form->addChild<WorkCombo>(appearance);
        choices->setLayoutHints(full);
        choices->onActivated = [this](int i){ select(i); };
        preview = form->addChild<ui::TextArea>();
        preview->setReadOnly(true);
        preview->setLayoutHints({.fillWidth=true,.preferredHeight=148});
        feedback = form->addChild<ui::Label>();
        feedback->setWrap(true);
        feedback->setLayoutHints(full);
        auto* actions = form->addChild<ui::Row>();
        actions->setSpacing(8);
        auto* snapshot = actions->addChild<WorkButton>(appearance, "Save a version");
        restore = actions->addChild<WorkButton>(appearance, "Restore selected");
        auto* done = actions->addChild<WorkButton>(appearance, "Done");
        done->onClicked = [this]{panel->close();};
        snapshot->onClicked = [this] {
            try { library.checkpoint(id,openedGeneration); reload(); feedback->setText("Saved this version."); }
            catch (const std::exception& e) { feedback->setText(e.what()); }
        };
        restore->onClicked = [this] {
            try {
                const auto choice = versions.at(choices->currentIndex());
                library.restore(id,openedGeneration,choice.number);
                panel->close();
                refresh();
            } catch (const std::exception& e) { feedback->setText(e.what()); }
        };
        try { openedGeneration = library.load(id).generation; reload(); }
        catch (const std::exception& e) {
            feedback->setText(e.what());
            snapshot->setEnabled(false);
            restore->setEnabled(false);
        }
        panel->show();
    }
};

VersionPanel::VersionPanel(ui::Window& window, Appearance& style, Library& library, std::function<bool()> flush,
                           std::function<void()> refresh)
    : state_(new State{window,style,library,std::move(flush),std::move(refresh),{},{},0,{}}) {}
VersionPanel::~VersionPanel() = default;
void VersionPanel::show(const std::string& draft) { state_->open(draft); }
}
