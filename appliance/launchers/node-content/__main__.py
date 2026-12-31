"""The node-content launcher: runs appliance.content.runner as __main__ (decisions 0019, 0063).

Run as `python3 -I -B /usr/lib/photo-wall/node/node-content`. PATH is the package directories
appliance.content.runner's imports reach, sorted; the build refuses any other (scripts/import_check.py).
"""
import runpy
import sys

PATH: tuple[str, ...] = (
    "/usr/lib/photo-wall/common",
    "/usr/lib/photo-wall/node-content",
)
ENTRY: str = "appliance.content.runner"

sys.path[:0] = PATH
runpy.run_module(ENTRY, run_name="__main__", alter_sys=True)
