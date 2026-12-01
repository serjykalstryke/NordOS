
#include <cstdlib>
#include <cstdio>
#include <filesystem>

#include <fcntl.h>
#include <sys/file.h>
#include <unistd.h>

#include "base/event_loop.h"
#include "base/file_watcher.h"
#include "base/paths.h"
#include "base/settings.h"

#include "scheduledfeature.h"

using namespace nord::base;

namespace {

class AppearanceScheduler
{
public:
    explicit AppearanceScheduler(
        const std::filesystem::path& directory)
        : m_path((directory / "appearance.conf").string())
        , m_state((directory / "appearance-schedule.conf").string())
        , m_feature(
            ScheduledFeature::Keys{
                "Appearance",
                "DarkMode",
                "DarkModeSchedule",
                "DarkModeHoldUntil",
                {},
                {}
            },
            m_state,
            ScheduleUtils::currentDateTime)
    {
        m_subscription = m_feature.enabledChanged.connect(
            [this](bool) { publish(); });

        m_watch = FileWatch::file(
            m_path,
            [this] { refresh(); });

        m_feature.start();
        refresh();
    }

    bool isActive() const
    {
        return m_watch.isActive();
    }

private:
    void refresh()
    {
        const Settings preferences(m_path);

        const bool automatic =
            preferences.stringValue("Mode", "Light") == "Auto";

        m_feature.setSchedule(
            automatic
                ? ScheduledFeature::SunsetToSunrise
                : ScheduledFeature::Never);

        if (automatic)
            publish();
    }

    void publish()
    {
        Settings preferences(m_path);

        // Scheduled updates must never override
        // the user's explicit Light or Dark selection.
        if (preferences.stringValue("Mode") != "Auto")
            return;

        const std::string effective =
            m_feature.enabled() ? "Dark" : "Light";

        // Avoid unnecessary writes and watcher feedback.
        if (preferences.stringValue("EffectiveMode") == effective)
            return;

        preferences.setValue("EffectiveMode", effective);

        if (!preferences.sync())
            std::fprintf(stderr,
                "Unable to publish scheduled appearance.\n");
    }

    std::string m_path;
    Settings m_state;
    ScheduledFeature m_feature;
    Subscription m_subscription;
    FileWatch m_watch;
};

} // namespace

int main()
{
    const char* xdg = std::getenv("XDG_CONFIG_HOME");

    const auto config =
        xdg && std::filesystem::path(xdg).is_absolute()
        ? std::filesystem::path(xdg)
        : std::filesystem::path(paths::configHome());

    const auto directory = config / "nordos";

    std::error_code error;
    std::filesystem::create_directories(directory, error);

    if (error)
        return 1;

    // Only one scheduler may manage this user's configuration.
    const auto lockPath = directory / "appearance-scheduler.lock";

    const int lock = open(
        lockPath.c_str(),
        O_CREAT | O_RDWR | O_CLOEXEC | O_NOFOLLOW,
        0600);

    if (lock < 0)
        return 1;

    if (flock(lock, LOCK_EX | LOCK_NB) != 0) {
        close(lock);
        return 1;
    }

    int result = 1;

    {
        EventLoop loop;
        AppearanceScheduler scheduler(directory);

        if (scheduler.isActive())
            result = loop.run();
    }

    close(lock);
    return result;
}
