#include <wayland-client.h>

#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

static const char *restricted[] = {
    "cutefish_shell_v1",
    "cutefish_computer_control_manager_v1",
    "cutefish_window_placement_v1",
    "ext_data_control_manager_v1",
    "zwlr_data_control_manager_v1",
    "ext_output_image_capture_source_manager_v1",
    "ext_foreign_toplevel_image_capture_source_manager_v1",
    "ext_image_copy_capture_manager_v1",
    "ext_foreign_toplevel_list_v1",
    "zwp_input_method_manager_v2",
    "zwp_virtual_keyboard_manager_v1"
};

static bool violation = false;
static bool compositor = false;
static bool shared_memory = false;
static bool shell = false;
static bool seat = false;

static void global(
    void *data,
    struct wl_registry *registry,
    uint32_t name,
    const char *interface,
    uint32_t version)
{
    (void)data;
    (void)registry;
    (void)name;

    printf("Available: %s v%u\n", interface, version);

    for (size_t i = 0;
         i < sizeof(restricted) / sizeof(restricted[0]);
         ++i) {

        if (strcmp(interface, restricted[i]) == 0) {
            fprintf(stderr,
                "Privileged protocol exposed: %s\n",
                interface);

            violation = true;
        }
    }

    if (strcmp(interface, "wl_compositor") == 0)
        compositor = true;

    if (strcmp(interface, "wl_shm") == 0)
        shared_memory = true;

    if (strcmp(interface, "xdg_wm_base") == 0)
        shell = true;

    if (strcmp(interface, "wl_seat") == 0)
        seat = true;
}

static void global_remove(
    void *data,
    struct wl_registry *registry,
    uint32_t name)
{
    (void)data;
    (void)registry;
    (void)name;
}

static const struct wl_registry_listener listener = {
    .global = global,
    .global_remove = global_remove
};

int main(void)
{
    alarm(10);

    struct wl_display *display =
        wl_display_connect(NULL);

    if (!display) {
        fprintf(stderr, "Wayland connection failed.\n");
        return 1;
    }

    struct wl_registry *registry =
        wl_display_get_registry(display);

    if (!registry) {
        wl_display_disconnect(display);
        return 2;
    }

    wl_registry_add_listener(
        registry, &listener, NULL);

    int result = wl_display_roundtrip(display);

    wl_registry_destroy(registry);
    wl_display_disconnect(display);

    if (result < 0)
        return 3;

    if (violation)
        return 4;

    if (!compositor ||
        !shared_memory ||
        !shell ||
        !seat) {

        fprintf(stderr,
            "Required application protocols unavailable.\n");

        return 5;
    }

    printf(
        "Ordinary application protocols available.\n"
        "Restricted compositor protocols remain hidden.\n");

    return 0;
}
