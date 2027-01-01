"""Check the setup file, central/frame_setup/setup.json (decision 0066 §6).

    python -m scripts.check_setup_file [--since REVISION]

Every entry passes the checks Central makes, or the exit status is 1 and each failure is printed. With
`--since`, a file that differs from the one at REVISION also has a higher number and news of its own: Central
offers only a higher number, and says the news when it does.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from central.frame_setup.setup_file import SetupFile, file_problems
from central.frame_setup.sync import SETUP_FILE

ROOT = Path(__file__).resolve().parents[1]


def problems(text: str, before: str | None) -> list[str]:
    """What is wrong with the file `text`, which was `before`; `before` None: nothing to compare with."""
    found = [f"{entry}: {why}" for entry, why in file_problems(SetupFile.model_validate_json(text)).items()]
    now, was = json.loads(text), None if before is None else json.loads(before)
    if was is None or now == was:
        return found
    if now["number"] <= was["number"]:
        found.append(f"number: it changed, so its number goes up from {was['number']}")
    if now["news"] == was.get("news"):
        found.append("news: it changed, so say what is new")
    return found


def _at(revision: str) -> str | None:
    """The file at `revision`; None where it had none. A revision that is not there is an error."""
    subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", f"{revision}^{{commit}}"], check=True)
    shown = subprocess.run(["git", "-C", str(ROOT), "show", f"{revision}:{SETUP_FILE}"], capture_output=True, text=True)
    return shown.stdout if shown.returncode == 0 else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--since", metavar="REVISION")
    since = parser.parse_args(argv).since
    found = problems((ROOT / SETUP_FILE).read_text(), None if since is None else _at(since))
    for line in found:
        print(f"{SETUP_FILE}: {line}", file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
