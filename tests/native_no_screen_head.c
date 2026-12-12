/* Disposable fixture only: a Weston module whose head appears on SIGHUP, so a headless compositor
 * started with --no-outputs gets its first screen while it runs, as a connector that comes on. */
#include <signal.h>
#include <libweston/libweston.h>
#include <libweston/windowed-output-api.h>
static int appear(int signal_number, void *data)
{
    (void)signal_number;
    struct weston_compositor *compositor = data;
    const struct weston_windowed_output_api *api =
        weston_windowed_output_get_api(compositor, WESTON_WINDOWED_OUTPUT_HEADLESS);
    if (!api || api->create_head(compositor->primary_backend, "HDMI-A-1") < 0)
        weston_log("native_no_screen_head: no head\n");
    return 1;
}
WL_EXPORT int wet_module_init(struct weston_compositor *compositor, int *argc, char *argv[])
{
    (void)argc; (void)argv;
    struct wl_event_loop *loop = wl_display_get_event_loop(compositor->wl_display);
    return wl_event_loop_add_signal(loop, SIGHUP, appear, compositor) ? 0 : -1;
}
