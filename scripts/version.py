"""
Check and bump the integration version.

    python3 scripts/version.py check        # manifest version is valid
    python3 scripts/version.py check v1.2.3 # ... and matches a release tag
    python3 scripts/version.py bump 1.2.3   # set it and date the changelog
    python3 scripts/version.py testzip 4    # dist/selec_em-X.Y.Z.4.zip

Versions are MAJOR.MINOR.PATCH, with an optional beta suffix: 1.2.0b1.
A test zip shows a fourth number, X.Y.Z.N, in Home Assistant; the repository
keeps X.Y.Z, so releases stay plain semantic versions.
"""

from __future__ import annotations

import datetime
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "custom_components" / "selec_em"
MANIFEST = INTEGRATION / "manifest.json"
DIST = ROOT / "dist"
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(b[1-9]\d*)?$")
UNRELEASED = "## [Unreleased]"


def fail(message: str) -> None:
    sys.exit(f"error: {message}")


def manifest_version() -> str:
    return json.loads(MANIFEST.read_text())["version"]


def check(tag: str | None) -> None:
    version = manifest_version()
    if not VERSION.match(version):
        fail(f"manifest version {version!r} is not MAJOR.MINOR.PATCH[bN]")
    if tag is not None and tag != f"v{version}":
        fail(f"tag {tag!r} does not match manifest version {version!r}")
    if tag is not None and f"## [{version}]" not in CHANGELOG.read_text():
        fail(f"CHANGELOG.md has no section for {version}")
    print(version)


def bump(version: str) -> None:
    if not VERSION.match(version):
        fail(f"{version!r} is not MAJOR.MINOR.PATCH[bN]")
    changelog = CHANGELOG.read_text()
    if f"## [{version}]" in changelog:
        fail(f"CHANGELOG.md already has a section for {version}")
    head, sep, rest = changelog.partition(UNRELEASED + "\n")
    if not sep or not rest.split("\n## ")[0].strip():
        fail("CHANGELOG.md has nothing under Unreleased")
    today = datetime.datetime.now(tz=datetime.UTC).date().isoformat()
    CHANGELOG.write_text(
        f"{head}{UNRELEASED}\n\n## [{version}] - {today}\n\n{rest.lstrip()}"
    )
    manifest = json.loads(MANIFEST.read_text())
    manifest["version"] = version
    MANIFEST.write_text(json.dumps(manifest, indent=2) + "\n")
    print(f"Version {version}. Commit, then tag v{version} and publish a release.")


def testzip(build: str) -> None:
    if not build.isdigit() or int(build) < 1:
        fail(f"build number {build!r} is not a whole number from 1")
    version = f"{manifest_version()}.{int(build)}"
    DIST.mkdir(exist_ok=True)
    target = DIST / f"selec_em-{version}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(INTEGRATION.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts:
                continue
            name = path.relative_to(ROOT).as_posix()
            if path == MANIFEST:
                manifest = json.loads(path.read_text())
                manifest["version"] = version
                archive.writestr(name, json.dumps(manifest, indent=2) + "\n")
            else:
                archive.write(path, name)
    print(target)


if __name__ == "__main__":
    match sys.argv[1:]:
        case ["check"]:
            check(None)
        case ["check", tag]:
            check(tag)
        case ["bump", version]:
            bump(version)
        case ["testzip", build]:
            testzip(build)
        case _:
            fail(__doc__ or "")
