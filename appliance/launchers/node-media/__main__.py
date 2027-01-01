"""The node-media launcher: runs appliance.content.workshop as __main__ (decisions 0019, 0069).

Run as `python3 -I -B /usr/lib/photo-wall/node/node-media`. PATH is the package directories
appliance.content.workshop's imports reach, sorted; the build refuses any other (scripts/import_check.py).
"""
import runpy
import sys

PATH: tuple[str, ...] = (
    "/usr/lib/photo-wall/common",
    "/usr/lib/photo-wall/node-content",
    "/usr/lib/photo-wall/node-kernel",
)
ENTRY: str = "appliance.content.workshop"

sys.path[:0] = PATH
runpy.run_module(ENTRY, run_name="__main__", alter_sys=True)
