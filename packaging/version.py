"""Check release numbers, or update them together before a release (Python 3.11+)."""
import argparse
from pathlib import Path
import re
import tomllib


ROOT = Path(__file__).resolve().parents[1]
# Match the current release only. Historical verification notes and dependency
# versions must survive a version bump unchanged.
REFERENCES = {
    "pyproject.toml": ('version = "{}"',),
    "judo_replay/__init__.py": ('__version__ = "{}"',),
    "README.md": ("# Tatami Replay {}\n",),
    "packaging/windows/README.md": ("Tatami Replay {} source",),
    "packaging/windows/INSTALL-WINDOWS.txt": (
        "TATAMI REPLAY {} - WINDOWS X64", "TatamiReplay-{}-Windows-x64-Setup.exe"),
    "packaging/windows/THIRD-PARTY.txt": ("payload-{}/runtime/LICENSE.txt",),
}


def version_parts(version):
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Use a numeric major.minor.patch version.")
    parts = tuple(map(int, version.split(".")))
    if max(parts) > 65535 or ".".join(map(str, parts)) != version:
        raise ValueError("Use version components from 0 to 65535 without leading zeros.")
    return parts


def release_version(root, new=None):
    with (root / "pyproject.toml").open("rb") as project:
        current = tomllib.load(project)["project"]["version"]
    previous = version_parts(current)
    if new is not None and version_parts(new) <= previous:
        raise ValueError(f"The new version must be higher than {current}.")

    edits = {}
    for name, references in REFERENCES.items():
        path = root / name
        text = path.read_text(encoding="utf-8")
        for reference in references:
            expected = reference.format(current)
            if text.count(expected) != 1:
                raise ValueError(f"{name} must contain exactly one {expected.strip()!r}.")
            if new is not None:
                text = text.replace(expected, reference.format(new))
        if new is not None:
            edits[path] = text
    for path, text in edits.items():
        path.write_text(text, encoding="utf-8")
    return new or current


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", nargs="?", help="New major.minor.patch version. Omit to check only.")
    try:
        print(release_version(ROOT, parser.parse_args().version))
    except ValueError as exc:
        parser.error(str(exc))
