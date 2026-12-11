#include <ui/application.h>
#include <ui/window.h>
#include <ui/layout.h>
#include <ui/label.h>
#include <ui/text_field.h>
#include <ui/dialog_window.h>
#include <ui/keys.h>

#include <pwd.h>
#include <unistd.h>

#include <memory>
#include <string>

namespace ui = nord::ui;

int main(int argc, char** argv)
{
    // Preview identity inherited from the process account.
    // Production identity will come from the trusted
    // NordOS session authority.

    const uid_t uid = getuid();

    if (uid == 0 || geteuid() != uid)
        return 2;

    const passwd* account = getpwuid(uid);

    if (!account)
        return 2;

    const std::string username = account->pw_name;

    ui::Application app(argc, argv);

    app.setApplicationId(
        "org.nordos.authorization.preview"
    );

    ui::Window window;

    window.setTitle("Administrator authorization");
    window.setAlwaysOnTop(true);
    window.setSkipTaskbar(true);

    auto content = std::make_unique<ui::Column>();

    content->setMargins({24, 24, 24, 24});
    content->setSpacing(12);

    const ui::LayoutHints fill{
        .fillWidth = true
    };

    auto* heading = content->addChild<ui::Label>(
        "Authorize application installation"
    );

    heading->setWeight(600);
    heading->setFontSize(17);
    heading->setWrap(true);
    heading->setLayoutHints(fill);

    auto* explanation = content->addChild<ui::Label>(
        "NordOS requires authorization to install "
        "Nord Consent Demo."
    );

    explanation->setWrap(true);
    explanation->setLayoutHints(fill);

    auto* identity = content->addChild<ui::Label>(
        username
    );

    identity->setWeight(600);
    identity->setFontSize(16);
    identity->setLayoutHints(fill);

    auto* accountLabel = content->addChild<ui::Label>(
        "Current user account"
    );

    accountLabel->setLayoutHints(fill);

    auto* password = content->addChild<ui::TextField>();

    password->setEchoMode(
        ui::TextField::EchoMode::Password
    );

    password->setPlaceholder("Enter your password");
    password->setMaximumLength(256);
    password->setClipboardEnabled(false);
    password->setContextMenuEnabled(false);
    password->setLayoutHints(fill);

    auto* note = content->addChild<ui::Label>(
        "Development preview. Use dummy credentials only."
    );

    note->setWrap(true);
    note->setLayoutHints(fill);

    auto* actions = content->addChild<ui::Row>();

    actions->setSpacing(10);

    auto* cancel = actions->addChild<ui::DialogButton>(
        "Cancel"
    );

    auto* authorize = actions->addChild<ui::DialogButton>(
        "Authorize",
        true
    );

    const auto reject = [&] {
        password->clear();
        app.quit(1);
    };

    const auto submit = [&] {
        if (password->text().empty()) {
            note->setText("Enter a test password.");
            password->setFocus();
            return;
        }

        password->clear();

        // Preview only. Never grant administrative authority.
        app.quit(1);
    };

    cancel->onClicked = reject;
    authorize->onClicked = submit;
    password->onAccepted = submit;

    window.onCloseRequested = reject;

    window.addShortcut(
        ui::NoModifier,
        ui::key::Escape,
        reject
    );

    window.setContentView(std::move(content));
    window.resize({460.0, 0.0});
    window.setFitsContentHeight(true);

    window.show();
    password->setFocus();
    window.activate();

    return app.run();
}
