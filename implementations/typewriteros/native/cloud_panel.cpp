#include "cloud_panel.h"
#include "workspace_controls.h"

#include <base/json.h>
#include <base/process.h>
#include <base/timer.h>
#include "writing_dialog.h"
#include <ui/label.h>
#include <ui/layout.h>
#include <ui/text_field.h>
#include <ui/window.h>

#include <chrono>
#include <cstdlib>

namespace nordwrite {
namespace ui = cutefish::ui;
namespace base = cutefish::base;
using Json = base::json::Value;
using namespace std::chrono_literals;

struct CloudPanel::State {
    ui::Window& parent;
    Appearance& appearance;
    const std::filesystem::path database;
    std::function<bool()> flush;
    std::function<std::string()> currentDraftId;
    std::function<void()> refresh;
    std::unique_ptr<ui::DialogWindow> dialog;
    ui::Column *loginForm{}, *accountActions{};
    ui::TextField *server{}, *email{}, *password{}, *name{};
    ui::Label *identity{}, *feedback{};
    WorkButton *submit{}, *toggle{}, *share{};
    std::string origin, account, message;
    bool signedIn{}, registering{}, shared{};
    base::Process process;
    base::Timer syncTimer;

    State(ui::Window& window, Appearance& style, std::filesystem::path dbPath, std::function<bool()> save,
          std::function<std::string()> active, std::function<void()> reload)
        : parent(window), appearance(style), database(std::move(dbPath)), flush(std::move(save)),
          currentDraftId(std::move(active)), refresh(std::move(reload)) {
        // The first callback runs after the editor has finished opening its library.
        syncTimer.onTimeout = [this] {
            syncTimer.start(60s);
            if (!process.isRunning() && (signedIn || !loadedStatus_))
                request(signedIn ? "sync" : "status");
        };
        syncTimer.start(100ms);
    }

    bool loadedStatus_{};
    bool visible() const { return dialog && dialog->window(); }

    void updateControls() {
        if (!visible()) return;
        const bool ready = !process.isRunning() && loadedStatus_;
        loginForm->setVisible(!signedIn);
        accountActions->setVisible(signedIn);
        loginForm->setEnabled(ready);
        accountActions->setEnabled(ready);
        name->setVisible(registering);
        submit->setText(registering ? "Create account" : "Sign in");
        toggle->setText(registering ? "Use existing account" : "Create an account…");
        identity->setText(signedIn ? account + "\n" + origin
            : "Connect to your Nord Cloud server to sync selected drafts across devices.");
        share->setEnabled(ready && !shared && !currentDraftId().empty());
        share->setText(shared ? "Sync enabled for draft" : "Sync this draft");
        feedback->setText(message);
        feedback->setVisible(!message.empty());
    }

    void request(const std::string& action) {
        if (process.isRunning()) return;
        if (action != "status" && !flush()) {
            message = "Save the open draft before continuing.";
            updateControls();
            return;
        }
        auto current = currentDraftId();
        auto data = Json::object({{"action", action}, {"draft_id", current}});
        if (action == "login" || action == "register") {
            data.insert("origin", server->text());
            data.insert("email", email->text());
            data.insert("password", password->text());
            if (registering) data.insert("display_name", name->text());
            password->clear();
        }
        process.setStandardInput(data.serialize());
        process.onFinished = [this, action, current](int, bool crashed) {
            auto response = Json::parse(process.standardOutput());
            if (crashed || !response || !response->isObject() || !response->contains("ok")) {
                message = "Nord Cloud could not finish. Your saved drafts are on this device.";
                updateControls();
                return;
            }
            const bool previousSignIn = signedIn;
            const std::string previousAccount = account, previousOrigin = origin;
            loadedStatus_ = true;
            signedIn = (*response)["signed_in"].toBool();
            account = (*response)["email"].toString();
            origin = (*response)["origin"].toString();
            shared = current == currentDraftId() && (*response)["shared"].toBool();
            const bool ok = (*response)["ok"].toBool();
            if (action != "status" || !ok)
                message = (*response)["message"].toString("Nord Cloud could not finish.");
            else if (message == "Checking account…") message.clear();
            if (signedIn) registering = false;
            if (visible() && server->text().empty() && !origin.empty()) server->setText(origin);
            if (previousSignIn != signedIn || previousAccount != account || previousOrigin != origin ||
                (*response)["changed"].toInt() || action == "share" ||
                (action == "sync" && !ok)) refresh();
            updateControls();
            if (ok && signedIn && (action == "login" || action == "register"))
                request("sync");
        };
        const char* helper = std::getenv("NORD_WRITE_SYNC_HELPER");
        if (action == "status") message = "Checking account…";
        else if (action == "sync" || action == "share") message = "Syncing…";
        else message = "Contacting Nord Cloud…";
        if (!process.start("/usr/bin/python3", {helper && *helper ? helper : "/usr/lib/nord-write/sync.py",
                                               "--database", database.string()})) {
            message = "Could not start the Nord Cloud client.";
        }
        updateControls();
    }

    void show() {
        if (visible()) return;
        dialog = std::make_unique<WritingDialog>(&parent, "Nord Cloud", 464);
        auto* form = dialog->setContent<ui::Column>();
        form->setSpacing(12);
        form->setMargins({8, 0, 8, 6});
        const ui::LayoutHints fill{.fillWidth = true};
        identity = form->addChild<ui::Label>();
        identity->setWrap(true);
        identity->setLayoutHints(fill);
        loginForm = form->addChild<ui::Column>();
        loginForm->setSpacing(8);
        loginForm->setLayoutHints(fill);
        auto field = [&](const char* caption) {
            auto* item = loginForm->addChild<WorkField>(appearance);
            item->setPlaceholder(caption);
            item->setLayoutHints(fill);
            return item;
        };
        server = field("Server address (https://…)");
        server->setText(origin);
        email = field("Email address");
        name = field("Your name");
        password = field("Password");
        password->setEchoMode(ui::TextField::EchoMode::Password);
        password->onAccepted = [this] { request(registering ? "register" : "login"); };
        auto* loginButtons = loginForm->addChild<ui::Row>();
        loginButtons->setSpacing(8);
        submit = loginButtons->addChild<WorkButton>(appearance, "Sign in");
        submit->onClicked = password->onAccepted;
        toggle = loginButtons->addChild<WorkButton>(appearance, "Create an account…");
        toggle->onClicked = [this] {
            registering = !registering;
            message = registering ? "Use a password of at least 12 characters." : "";
            updateControls();
        };
        accountActions = form->addChild<ui::Column>();
        accountActions->setSpacing(8);
        accountActions->setLayoutHints(fill);
        auto* actions = accountActions->addChild<ui::Row>();
        actions->setSpacing(8);
        auto* sync = actions->addChild<WorkButton>(appearance, "Sync now");
        sync->onClicked = [this] { request("sync"); };
        share = actions->addChild<WorkButton>(appearance, "Sync this draft");
        share->onClicked = [this] { request("share"); };
        auto* logout = accountActions->addChild<WorkButton>(appearance, "Sign out");
        logout->onClicked = [this] { request("logout"); };
        feedback = form->addChild<ui::Label>();
        feedback->setLayoutHints(fill);
        feedback->setWrap(true);
        auto* done = form->addChild<WorkButton>(appearance, "Done");
        done->setLayoutHints({.alignment = ui::Alignment::End});
        done->onClicked = [this] { dialog->close(); };
        updateControls();
        dialog->show();
        if (!process.isRunning()) request("status");
    }
};

CloudPanel::CloudPanel(ui::Window& parent, Appearance& style, std::filesystem::path database,
                       std::function<bool()> flush, std::function<std::string()> currentDraftId,
                       std::function<void()> refresh)
    : state_(std::make_unique<State>(parent, style, std::move(database), std::move(flush),
                                     std::move(currentDraftId), std::move(refresh))) {}
CloudPanel::~CloudPanel() = default;
void CloudPanel::show() { state_->show(); }

} // namespace nordwrite
