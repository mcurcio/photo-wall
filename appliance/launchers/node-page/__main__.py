"""The node-page launcher: runs appliance.page.runner as __main__ (decisions 0019, 0055).

Run as `python3 -I -B /usr/lib/photo-wall/node/node-page`. PATH is the package directories
appliance.page.runner's imports reach, sorted; the build refuses any other (scripts/import_check.py).
"""
import runpy
import sys

PATH: tuple[str, ...] = (
    "/usr/lib/photo-wall/common",
    "/usr/lib/photo-wall/node-kernel",
    "/usr/lib/photo-wall/node-page",
    "/usr/lib/photo-wall/uplink",
)
ENTRY: str = "appliance.page.runner"

sys.path[:0] = PATH
runpy.run_module(ENTRY, run_name="__main__", alter_sys=True)
