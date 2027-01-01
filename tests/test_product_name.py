"""What a person reads calls the product Hearth (owner, 2027-01-01). The repository, packages, environment
variables and comments keep `photo-wall` until each is renamed, so only words that reach a screen, a
message or the API's title are checked."""

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
OLD_NAME = "Photo Wall"
CONSOLE = (ROOT / "central/console/index.html", ROOT / "central/frame_setup/setup.json",
           *sorted(path for path in (ROOT / "central/console/src").rglob("*") if path.is_file()))


def spoken(source: str) -> list[str]:
    """Every string literal of a module but its docstrings, an f-string's fixed parts included."""
    tree = ast.parse(source)
    unspoken = {id(node.value) for node in ast.walk(tree)
                if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    return [node.value for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in unspoken]


def test_the_console_never_says_the_old_name():
    assert [str(path.relative_to(ROOT)) for path in CONSOLE
            if OLD_NAME in path.read_text(encoding="utf-8", errors="ignore")] == []


@pytest.mark.parametrize("package", ["central", "appliance", "player"])
def test_no_words_of_a_package_say_the_old_name(package):
    said = {}
    for path in sorted((ROOT / package).rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        if "node_modules" in path.parts or OLD_NAME not in source:
            continue
        words = [literal for literal in spoken(source) if OLD_NAME in literal]
        if words:
            said[str(path.relative_to(ROOT))] = words
    assert said == {}


def test_spoken_reads_fstrings_and_skips_docstrings():
    assert spoken('"""Photo Wall"""\nsay = f"Photo Wall {1}"\n') == ["Photo Wall "]
