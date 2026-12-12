"""Assemble the standalone Windows release candidate and its checksum."""
import json
import os
import subprocess

import BUILD_V300_FAST_STOP as package
from v245_features import DISPLAY_VERSION, VERSION


def main():
    commit = os.environ.get("GITHUB_SHA") or subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=package.BASE, text=True).strip()
    readme = "README_V300_RC2.md"
    files = tuple(name for name in package.FILES if not name.startswith("README"))
    manifest = package.BASE / "BUILD_INFO.json"
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump({"display_version": DISPLAY_VERSION, "build": "v3.0.0-rc.2",
                   "engine_version": VERSION, "source_commit": commit}, stream, indent=2)
    try:
        package.main(name="LRC_Bulk_Finder_v3_0_0_RC2_Windows.zip",
                     files=files + (readme, manifest.name), readme=readme,
                     marker=DISPLAY_VERSION.encode("ascii"))
    finally:
        manifest.unlink()


if __name__ == "__main__":
    main()
