#include <base/event_loop.h>
#include <base/timer.h>
#include <base/user_api.h>

#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <iostream>
#include <optional>
#include <string>
#include <utility>

using namespace nord::base;

int main()
{
    if (std::filesystem::exists("/UserSpace") ||
        std::filesystem::exists("/ApplicationSpace") ||
        std::filesystem::exists("/KernelSpace")) {
        std::cerr << "Host filesystem exposed.\n";
        return 1;
    }

    const char* channel =
        std::getenv("NORD_USER_API_CHANNEL");

    if (!channel ||
        std::string(channel) != "stdin-seqpacket-v1") {
        std::cerr << "Session transport unavailable.\n";
        return 2;
    }

    EventLoop loop;

    // The broker must ignore this claimed application
    // identity and use the verified launch identity.
    UserApiClient client(
        "untrusted.claim",
        "/nonexistent/nord-user-api",
        &loop);

    auto request = [&](
        const std::string& operation,
        json::Value::Object parameters)
        -> std::optional<UserApiClient::Result>
    {
        std::optional<UserApiClient::Result> result;

        Timer timeout(&loop);
        timeout.setSingleShot(true);
        timeout.onTimeout = [&] { loop.quit(); };

        if (!client.request(
                operation,
                std::move(parameters),
                [&](auto response) {
                    result = std::move(response);
                    loop.quit();
                }))
            return std::nullopt;

        timeout.start(std::chrono::seconds(5));

        loop.run();

        return result;
    };


    auto requestFileCapability = [&]()
        -> std::optional<UserApiClient::Result>
    {
        std::optional<UserApiClient::Result> result;

        if (!client.requestCapability(
                "documents.read",
                "file",
                "read",
                "once",
                [&](auto response) {
                    result = std::move(response);
                    loop.quit();
                }))
            return std::nullopt;

        loop.run();
        return result;
    };

    auto folders = request(
        "documents.folders",
        {{"folder", ""}});

    if (!folders || !folders->ok ||
        !folders->data["directories"].isArray()) {
        std::cerr << "Directory request failed.\n";
        return 3;
    }

    auto denied = request(
        "documents.export_text",
        {
            {"filename", "denied.txt"},
            {"text", "Unauthorized content"}
        });

    if (!denied || denied->ok ||
        denied->error != "User authorization denied.") {
        std::cerr << "Authorization denial failed.\n";
        return 4;
    }

    auto exported = request(
        "documents.export_text",
        {
            {"filename", "native-sdk.md"},
            {"text", "# NordOS\n\nNative SDK validated."}
        });

    if (!exported || !exported->ok ||
        exported->data["filename"].toString()
            != "native-sdk.md") {
        std::cerr << "Authorized export failed.\n";
        return 5;
    }

    auto forbidden = request(
        "kernel.execute", {});

    if (!forbidden || forbidden->ok) {
        std::cerr << "Operation restriction failed.\n";
        return 6;
    }

    const std::string manuscript(
        1024 * 1024, 'N');

    auto largeDenied = request(
        "documents.export_text",
        {
            {"filename", "denied.txt"},
            {"text", manuscript}
        });

    if (!largeDenied || largeDenied->ok ||
        largeDenied->error != "User authorization denied.") {
        std::cerr << "Large request denial failed.\n";
        return 7;
    }

    auto largeExport = request(
        "documents.export_text",
        {
            {"filename", "large-native.md"},
            {"text", manuscript}
        });

    if (!largeExport || !largeExport->ok) {
        std::cerr << "Large native export failed.\n";
        return 8;
    }


    auto rejectedCapability = requestFileCapability();

    if (!rejectedCapability || rejectedCapability->ok ||
        rejectedCapability->error !=
            "Resource selection or authorization denied.") {
        std::cerr << "Capability denial failed.\n";
        return 9;
    }

    auto selected = requestFileCapability();

    if (!selected || !selected->ok ||
        !selected->data["approved"].toBool() ||
        !selected->data["provisioned"].toBool()) {
        std::cerr << "Capability provisioning failed: "
                  << (selected ? selected->error : "No response")
                  << "\n";
        return 10;
    }

    const auto selectedPath =
        selected->data["path"].toString();

    if (selectedPath.rfind(
            "/run/nord/user-space/Session/", 0) != 0) {
        std::cerr << "Invalid Session resource path.\n";
        return 11;
    }

    std::ifstream input(selectedPath);

    if (!input.is_open()) {
        std::cerr << "Authorized file could not be opened.\n";
        return 12;
    }

    const std::string contents(
        (std::istreambuf_iterator<char>(input)),
        std::istreambuf_iterator<char>());

    if (contents != "NordOS native capability probe") {
        std::cerr << "Unexpected resource contents.\n";
        return 13;
    }

    input.close();

    std::fstream writable(
        selectedPath,
        std::ios::in | std::ios::out
    );

    if (writable.is_open()) {
        std::cerr << "Read-only grant permits writing.\n";
        return 14;
    }

    std::cout
        << "Native resource capability validated.\n";

    std::cout
        << "Native C++ sealed document transport validated.\n";

    std::cout
        << "Native C++ User API session validated.\n";

    return 0;
}
