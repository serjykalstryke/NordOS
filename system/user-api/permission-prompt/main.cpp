#include <ui/application.h>
#include <ui/window.h>
#include <ui/layout.h>
#include <ui/label.h>
#include <ui/dialog_window.h>
#include <ui/keys.h>

#include <memory>
#include <string>

namespace ui = nord::ui;

int main(int argc, char** argv)
{
    if (argc != 5)
        return 2;

    const std::string application = argv[1];
    const std::string operation = argv[2];
    const std::string directory = argv[3];
    const std::string filename = argv[4];

    const bool exporting =
        operation == "documents.export_text";

    const bool sharing =
        operation == "resources.share";

    if (!exporting && !sharing &&
        operation != "documents.folders")
        return 2;

    ui::Application app(argc, argv);

    app.setApplicationId("org.nordos.permissions");

    ui::Window window;

    window.setTitle("User Space permission");
    window.setAlwaysOnTop(true);
    window.setSkipTaskbar(true);

    bool allowed = false;
    int decision = 1;

    auto content = std::make_unique<ui::Column>();

    content->setMargins({20, 20, 20, 20});
    content->setSpacing(12);

    const ui::LayoutHints fill{.fillWidth = true};

    auto* heading = content->addChild<ui::Label>(
        sharing
            ? "Share this file?"
            : exporting
                ? "Allow document export?"
                : "Allow directory access?"
    );

    heading->setWeight(600);
    heading->setFontSize(17);
    heading->setLayoutHints(fill);

    auto* requester = content->addChild<ui::Label>(
        "Requesting application: " + application
    );

    requester->setWrap(true);
    requester->setLayoutHints(fill);

    auto* explanation = content->addChild<ui::Label>(
        sharing
            ? "Choose how this application may access your file."
            : exporting
            ? "The application wants to create a copy "
              "of a document in your personal files."
            : "The application wants to list folders "
              "in your personal files."
    );

    explanation->setWrap(true);
    explanation->setLayoutHints(fill);

    auto* location = content->addChild<ui::Label>(
        "Location: " + directory
    );

    location->setWrap(true);
    location->setLayoutHints(fill);

    if (exporting || sharing) {
        auto* name = content->addChild<ui::Label>(
            "Document: " + filename
        );

        name->setWrap(true);
        name->setLayoutHints(fill);
    }

    auto* note = content->addChild<ui::Label>(
        sharing
            ? "Share once is read-only until the application closes. "
              "Connections persist until revoked."
            : "This permission applies only to this request."
    );

    note->setWrap(true);
    note->setLayoutHints(fill);

    auto* actions = content->addChild<ui::Row>();

    actions->setSpacing(10);

    auto* deny = actions->addChild<ui::DialogButton>(
        "Don't allow"
    );

    auto* allow = actions->addChild<ui::DialogButton>(
        sharing ? "Share once" : "Allow once", true
    );

    deny->onClicked = [&] {
        app.quit(1);
    };

    allow->onClicked = [&] {
        allowed = true;
        decision = 0;
        app.quit(0);
    };

    if (sharing) {
        auto addConnectionChoice = [&](const std::string& label, int code) {
            auto* button = content->addChild<ui::DialogButton>(label);

            button->onClicked = [&, code] {
                decision = code;
                app.quit(code);
            };
        };

        addConnectionChoice("Connect file — read only", 3);
        addConnectionChoice("Connect file — read and write", 4);
        addConnectionChoice("Connect containing folder — read only", 5);
        addConnectionChoice("Connect containing folder — read and write", 6);
    }

    window.onCloseRequested = [&] {
        app.quit(1);
    };

    window.addShortcut(
        ui::NoModifier,
        ui::key::Escape,
        [&] { app.quit(1); }
    );

    window.setContentView(std::move(content));
    window.resize({460, 0});
    window.setFitsContentHeight(true);
    window.show();
    deny->setFocus();
    window.activate();

    const int result = app.run();

    if (sharing)
        return decision;

    return allowed && result == 0 ? 0 : 1;
}
