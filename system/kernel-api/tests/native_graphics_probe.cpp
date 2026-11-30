#include <base/event_loop.h>
#include <base/timer.h>
#include <ui/application.h>
#include <ui/label.h>
#include <ui/layout.h>
#include <ui/window.h>

#include <EGL/egl.h>
#include <GLES3/gl3.h>

#include <algorithm>
#include <chrono>
#include <cctype>
#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <memory>
#include <string>

#include <sys/stat.h>

namespace fs = std::filesystem;

using namespace nord::ui;

static bool usesRenderDevice(const char* selected)
{
    struct stat device{};

    if (!selected ||
        stat(selected, &device) != 0 ||
        !S_ISCHR(device.st_mode))
        return false;

    for (const auto& entry :
         fs::directory_iterator("/proc/self/fd")) {

        struct stat opened{};

        if (stat(entry.path().c_str(), &opened) == 0 &&
            S_ISCHR(opened.st_mode) &&
            opened.st_rdev == device.st_rdev)
            return true;
    }

    return false;
}

int main(int argc, char** argv)
{
    if (fs::exists("/UserSpace") ||
        fs::exists("/ApplicationSpace") ||
        fs::exists("/KernelSpace") ||
        fs::exists("/dev/input")) {

        std::cerr << "Unexpected host access.\n";
        return 1;
    }

    Application application(argc, argv);

    application.setApplicationId(
        "org.nordos.graphics-probe");

    Window window;

    window.setTitle(
        "NordOS Confined Graphics Test");

    window.resize({520, 240});

    auto content = std::make_unique<Column>();

    content->setMargins({24, 24, 24, 24});
    content->setSpacing(16);

    auto* heading = content->addChild<Label>(
        "NordOS Graphics Runtime");

    heading->setFontSize(24);
    heading->setWeight(600);

    auto* message = content->addChild<Label>(
        "This native Nord Toolkit window is running "
        "inside an isolated Application Space runtime.");

    message->setWrap(true);

    content->addChild<Label>(
        "Wayland / EGL / OpenGL ES / Skia");

    window.setContentView(std::move(content));

    window.show();

    nord::base::Timer timer(&application.loop());

    timer.setSingleShot(true);

    timer.onTimeout = [&] {
        application.quit();
    };

    timer.start(std::chrono::seconds(3));

    const int result = application.run();

    if (result != 0)
        return result;

    const auto frames = window.frameStatistics();

    std::cout
        << "Frames rendered: " << frames.rendered
        << "\nFrames presented: " << frames.presented
        << "\nFrames discarded: " << frames.discarded
        << '\n';

    if (!frames.rendered || !frames.presented) {
        std::cerr << "No presented native frame.\n";
        return 2;
    }

    if (eglGetCurrentContext() == EGL_NO_CONTEXT) {
        std::cerr << "No current EGL context.\n";
        return 3;
    }

    const auto* renderer = glGetString(GL_RENDERER);
    const auto* vendor = glGetString(GL_VENDOR);
    const auto* version = glGetString(GL_VERSION);

    if (!renderer || !vendor || !version)
        return 4;

    std::cout
        << "GL renderer: " << renderer
        << "\nGL vendor: " << vendor
        << "\nGL version: " << version
        << '\n';

    std::string name(
        reinterpret_cast<const char*>(renderer));

    std::transform(
        name.begin(),
        name.end(),
        name.begin(),
        [](unsigned char c) {
            return std::tolower(c);
        });

    for (const char* software : {
        "llvmpipe",
        "softpipe",
        "swrast",
        "swiftshader",
        "software rasterizer"
    }) {
        if (name.find(software) != std::string::npos) {
            std::cerr
                << "Software rendering detected.\n";
            return 5;
        }
    }

    const char* selected =
        std::getenv("NORD_GPU_RENDER_NODE");

    if (!usesRenderDevice(selected)) {
        std::cerr
            << "Selected GPU render device is not "
               "open in the graphics process.\n";
        return 6;
    }

    std::cout
        << "Active render device: " << selected
        << "\nConfined native accelerated rendering "
           "validated.\n";

    return 0;
}
