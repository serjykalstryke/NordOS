#include <base/event_loop.h>
#include <base/user_api.h>

#include <chrono>
#include <iostream>
#include <string>

using namespace nord::base;

int main(int argc, char** argv)
{
    if (argc != 2)
        return 1;

    const std::string mode = argv[1];

    EventLoop loop;

    UserApiClient client(
        "untrusted.claim",
        "/nonexistent/nord-user-api",
        &loop);

    loop.startTimer(
        std::chrono::seconds(10),
        false,
        [&] {
            std::cerr << "Import probe timed out.\n";
            loop.quit(9);
        });

    const std::string operation =
        mode == "unsolicited"
        ? "documents.files"
        : "documents.import_text";

    json::Value::Object parameters;

    if (operation == "documents.import_text") {
        parameters.emplace_back(
            "filename",
            json::Value(
                mode == "denied"
                ? "denied.md"
                : "allowed.md"));
    }

    const bool started = client.request(
        operation,
        parameters,
        [&](UserApiClient::Result result) {

            if (mode == "reject" ||
                mode == "unsolicited") {

                if (result.ok ||
                    result.error.empty()) {

                    loop.quit(2);
                    return;
                }

                // Malformed transport invalidates
                // the connection, without CLI fallback.
                if (client.request(
                        "documents.files",
                        {},
                        [](auto) {})) {

                    loop.quit(3);
                    return;
                }

                std::cout
                    << "Invalid response rejected.\n";

                loop.quit(0);
                return;
            }

            if (mode == "denied") {
                loop.quit(
                    !result.ok &&
                    result.error ==
                        "User authorization denied."
                    ? 0 : 4);
                return;
            }

            const std::string expected =
                mode == "small"
                ? "NordOS"
                : std::string(1048576, 'N');

            if (!result.ok ||
                result.data["text"].toString()
                    != expected) {

                std::cerr
                    << "Import validation failed: "
                    << result.error << '\n';

                loop.quit(5);
                return;
            }

            std::cout
                << "Native document import validated: "
                << expected.size()
                << " bytes.\n";

            loop.quit(0);
        });

    if (!started)
        return 6;

    return loop.run();
}
