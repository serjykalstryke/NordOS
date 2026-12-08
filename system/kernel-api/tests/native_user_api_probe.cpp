#include <base/event_loop.h>
#include <base/timer.h>
#include <base/user_api.h>

#include <chrono>
#include <cerrno>
#include <cstdlib>
#include <cstring>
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


    auto requestResourceCapability = [&](
        const std::string& capability,
        const std::string& access,
        const std::string& resourceKind = "file")
        -> std::optional<UserApiClient::Result>
    {
        std::optional<UserApiClient::Result> result;

        if (!client.requestCapability(
                capability,
                resourceKind,
                access,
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


    auto rejectedCapability = requestResourceCapability(
        "documents.read", "read");

    if (!rejectedCapability || rejectedCapability->ok ||
        rejectedCapability->error !=
            "Resource selection or authorization denied.") {
        std::cerr << "Capability denial failed.\n";
        return 9;
    }

    auto selected = requestResourceCapability(
        "documents.read", "read");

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

    // Request a separate writable working copy.
    auto writableSelection = requestResourceCapability(
        "documents.sync", "write");

    if (!writableSelection || !writableSelection->ok ||
        !writableSelection->data["approved"].toBool() ||
        !writableSelection->data["provisioned"].toBool()) {
        std::cerr << "Synchronization capability provisioning failed: "
                  << (writableSelection
                      ? writableSelection->error
                      : "No response")
                  << "\n";
        return 15;
    }

    const auto writablePath =
        writableSelection->data["path"].toString();

    if (writablePath.rfind(
            "/run/nord/user-space/Session/", 0) != 0) {
        std::cerr << "Invalid writable Session resource path.\n";
        return 16;
    }

    // The working copy must initially contain the selected document.
    errno = 0;

    std::ifstream workingCopyInput(
        writablePath, std::ios::binary);

    if (!workingCopyInput.is_open()) {
        std::error_code pathError;
        const bool exists =
            std::filesystem::exists(writablePath, pathError);

        std::cerr
            << "Working copy could not be read."
            << "\nPath: " << writablePath
            << "\nExists: " << exists
            << "\nFilesystem error: " << pathError.message()
            << "\nErrno: " << errno
            << " (" << std::strerror(errno) << ")\n";

        return 17;
    }

    const std::string originalWorkingCopy(
        (std::istreambuf_iterator<char>(workingCopyInput)),
        std::istreambuf_iterator<char>());

    workingCopyInput.close();

    if (originalWorkingCopy !=
        "NordOS native capability probe") {
        std::cerr << "Working copy contents are incorrect.\n";
        return 18;
    }

    // Modify the working copy through the native application.
    const std::string modifiedContents =
        "NordOS native working copy modified";

    {
        std::ofstream output(
            writablePath,
            std::ios::binary | std::ios::trunc);

        if (!output.is_open()) {
            std::cerr << "Working copy could not be opened for writing.\n";
            return 19;
        }

        output.write(
            modifiedContents.data(),
            static_cast<std::streamsize>(modifiedContents.size()));

        if (!output) {
            std::cerr << "Working copy modification failed.\n";
            return 20;
        }
    }

    // Verify the modified contents through the native filesystem view.
    std::ifstream modifiedInput(
        writablePath, std::ios::binary);

    const std::string verifiedContents(
        (std::istreambuf_iterator<char>(modifiedInput)),
        std::istreambuf_iterator<char>());

    if (verifiedContents != modifiedContents) {
        std::cerr << "Working copy modification was not retained.\n";
        return 21;
    }

    const auto documentId = writableSelection->data["document_id"].toString();
    if (documentId.empty()) {
        std::cerr << "Writable grant returned no document identifier.\n";
        return 22;
    }

    auto committed = request(
        "documents.commit", {{"document_id", documentId}});
    if (!committed || !committed->ok || !committed->data["committed"].toBool()) {
        std::cerr << "Working copy commit failed: "
                  << (committed ? committed->error : "No response") << "\n";
        return 23;
    }


    auto deniedDeletion = request(
        "documents.delete", {
            {"folder", ""},
            {"filename", "deny-delete.txt"}
        });

    if (!deniedDeletion || deniedDeletion->ok ||
        deniedDeletion->error != "User authorization denied.") {
        std::cerr << "Document deletion denial failed.\n";
        return 24;
    }

    auto approvedDeletion = request(
        "documents.delete", {
            {"folder", ""},
            {"filename", "approve-delete.txt"}
        });

    if (!approvedDeletion || !approvedDeletion->ok ||
        !approvedDeletion->data["deleted"].toBool()) {
        std::cerr << "Authorized document deletion failed.\n";
        return 25;
    }

    auto deniedDirectory = requestResourceCapability(
        "directories.read", "read", "directory");

    if (!deniedDirectory || deniedDirectory->ok) {
        std::cerr << "Directory authorization denial failed.\n";
        return 26;
    }

    auto directory = requestResourceCapability(
        "directories.read", "read", "directory");

    if (!directory || !directory->ok ||
        !directory->data["approved"].toBool() ||
        !directory->data["provisioned"].toBool()) {
        std::cerr << "Directory provisioning failed.\n";
        return 27;
    }

    const auto directoryPath =
        directory->data["path"].toString();

    if (directoryPath.rfind(
            "/run/nord/user-space/Session/", 0) != 0 ||
        !std::filesystem::is_directory(directoryPath)) {
        std::cerr << "Invalid directory snapshot path.\n";
        return 28;
    }

    const auto nestedDocument =
        std::filesystem::path(directoryPath)
        / "nested" / "document.txt";

    std::ifstream directoryInput(nestedDocument);

    if (!directoryInput.is_open()) {
        std::cerr << "Snapshot document unavailable.\n";
        return 29;
    }

    const std::string snapshotContents(
        (std::istreambuf_iterator<char>(directoryInput)),
        std::istreambuf_iterator<char>());

    directoryInput.close();

    if (snapshotContents != "NordOS directory snapshot probe") {
        std::cerr << "Incorrect directory snapshot contents.\n";
        return 30;
    }

    std::ofstream forbiddenWrite(
        nestedDocument, std::ios::trunc);

    if (forbiddenWrite.is_open()) {
        std::cerr << "Directory snapshot permits writing.\n";
        return 31;
    }

    std::error_code directoryError;

    if (std::filesystem::create_directory(
            std::filesystem::path(directoryPath) / "unauthorized",
            directoryError)) {
        std::cerr << "Directory snapshot permits creation.\n";
        return 32;
    }

    std::cout << "Native C++ document deletion validated.\n";
    std::cout << "Native C++ directory snapshot validated.\n";

    std::cout << "Native C++ document write-back validated.\n";

    std::cout
        << "Native resource capability validated.\n";

    std::cout
        << "Native C++ synchronized document capability validated.\n";

    std::cout
        << "Native C++ sealed document transport validated.\n";

    std::cout
        << "Native C++ User API session validated.\n";

    return 0;
}
