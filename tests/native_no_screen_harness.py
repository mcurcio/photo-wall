"""A compositor that starts with no screen draws on the first one that appears (the bench, the test
Pi, 2026-12-11: a Node started with both connectors disconnected stayed dark).

Run only inside the display harness container (scripts/run_display_harness.py), before the other
harnesses, which put their own private client in the installed one's place. A real headless Weston
starts on the packaged weston.ini with no Output (`--no-outputs`), the installed shell and its
production private client, and tests/native_no_screen_head.c, whose head appears on SIGHUP. The
harness is Display Host's controller, on the installed WestonBackend and DisplayHost.

What it cannot show: Weston's own exit with no screen is its DRM frontend's alone
(frontend/main.c `drm_process_layoutputs`), and the container has no DRM device, so a headless
Weston would stay up without the packaged setting too. The setting's value is held by
tests/node/display/test_node_display_runner.py; here Weston must have read the packaged file, and
its frontend must still know the option.

1. up_with_no_screen: Weston says which configuration it read, the shell answers the controller,
   which knows no Output, and that is still so once the shell has started its private client.
2. the_first_screen_draws: the head appears; the controller hears the Output connected, and the
   shell that the holding slate was presented on it, in the same Weston.
"""
import os
import pathlib
import signal
import socket
import subprocess
import sys
import time

sys.path.insert(0, "/repo")     # contracts, the checkout's, as the other harnesses read them
DISPLAY = "/usr/lib/photo-wall/node-display"
sys.path += [DISPLAY, "/usr/lib/photo-wall/node-kernel"]

from appliance.display_host.weston import DiagnosticPresentation, WestonBackend  # noqa: E402

CONFIG = f"{DISPLAY}/appliance/display_host/weston.ini"
ROOT = pathlib.Path("/tmp/pw-no-screen")
LOG = pathlib.Path("/tmp/pw-weston.log")     # scripts/run_display_harness.py prints it on failure
HEAD = "/tmp/pw-no-screen-head.so"
OUTPUT = "HDMI-A-1"


def build_head() -> None:
    flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "libweston-14"], text=True).split()
    subprocess.run(["cc", "-shared", "-fPIC", "-Wall", "-Wextra", "-Werror",
                    "/smoke/native_no_screen_head.c", "-o", HEAD, *flags], check=True)


def frontend_knows_the_option() -> None:
    """Weston ignores an option it does not know, so a Weston that renamed it would start as before."""
    linked = subprocess.check_output(["ldd", "/usr/bin/weston"], text=True).splitlines()
    (frontend,) = [line.split()[2] for line in linked if "libexec_weston" in line]
    assert b"require-outputs\0" in pathlib.Path(frontend).read_bytes(), frontend


def until(check, what: str, weston: subprocess.Popen, seconds: float = 10.0):
    end = time.monotonic() + seconds
    while not (found := check()):
        assert weston.poll() is None, ("weston_exited", weston.returncode)
        assert time.monotonic() < end, what
        time.sleep(0.02)
    return found


def private_client_runs(weston: subprocess.Popen) -> bool:
    """The shell's private client is Weston's child (its argv[0]), started after the first tick."""
    children = pathlib.Path(f"/proc/{weston.pid}/task/{weston.pid}/children").read_text().split()
    return any(b"diagnostic-client" in pathlib.Path(f"/proc/{child}/cmdline").read_bytes()
               for child in children)


def main() -> None:
    build_head()
    frontend_knows_the_option()
    ROOT.mkdir(mode=0o700)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(ROOT), "PHOTO_WALL_CONTROLLER_UID": "0"}
    with LOG.open("w") as log:
        weston = subprocess.Popen(
            ["weston", f"--config={CONFIG}", "--backend=headless", "--no-outputs", "--renderer=pixman",
             f"--shell={DISPLAY}/photo-wall-shell.so", f"--modules={HEAD}", "--width=640", "--height=480",
             "--socket=wayland-0", "--idle-time=0", "--debug"], env=env, stdout=log, stderr=log)
    try:
        until((ROOT / "control.sock").exists, "control_socket", weston)
        with socket.socket(socket.AF_UNIX, socket.SOCK_SEQPACKET) as channel:
            channel.connect(str(ROOT / "control.sock"))
            backend = WestonBackend(channel, display_uid=0, compositor_pid=weston.pid,
                                    verify_process=lambda _grant: False,
                                    process_alive=lambda _grant: False)
            # The shell's hello: Weston runs its event loop, so the head module is loaded.
            host = backend.initialize()
            assert f"Using config file '{CONFIG}'" in LOG.read_text()
            until(lambda: private_client_runs(weston), "private_client", weston)
            assert backend.dispatch() is None and host.states() == (), host.states()
            print("PASS up_with_no_screen", flush=True)

            weston.send_signal(signal.SIGHUP)
            drawn = until(lambda: isinstance(seen := backend.dispatch(), DiagnosticPresentation) and seen,
                          "slate_not_presented", weston)
            (state,) = host.states()
            assert state.connected and state.key == drawn.output, (state, drawn)
            assert state.key.output_id == OUTPUT, state
            print("PASS the_first_screen_draws", flush=True)
    finally:
        weston.terminate()
        try:
            weston.wait(timeout=3)
        except subprocess.TimeoutExpired:
            weston.kill()
            weston.wait()


if __name__ == "__main__":
    main()
