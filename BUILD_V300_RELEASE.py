"""Build the two Windows launchers and package only the public 3.0.0 files."""
from __future__ import annotations

import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import zipfile

from v245_features import DISPLAY_VERSION, VERSION
from LRC_Bulk_Finder import VERSION as ENGINE_VERSION

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
NAME = "LRC_Bulk_Finder_v3_0_0_Windows_x64.zip"
GUI = "LRC_Control_Center"
WORKER = "LRC_Bulk_Finder_Worker"
DATA = ("Greek_Artists.csv", "Greek_Aliases.csv", "Greek_Words.csv",
        "Greek_Words_Expanded.csv", "Greek_Words_Wikipedia.csv", "Greek_Lexicon.sqlite3",
        "g2g_sidecar.py", "LRCLIB_CONTACT.txt", "LICENSE",
        "LAUNCH_LRC_BULK_FINDER_WINDOWS.cmd", "START_HERE.txt")
SHARED = ("LRC_Bulk_Finder", "startup_io", "g2g_auto", "g2g_integration",
          "incremental_library", "stage_counters", "stop_control", "worker_stop",
          "search_profiles", "search_checkpoint", "v250_manager", "sidecar_ownership",
          "v298_candidate_workbench", "v297_provider_intelligence", "v296_provider_tiers",
          "QA_V300_FROZEN_STARTUP", "QA_V300_FROZEN_STOP")


def version_file(name):
    """Supply the Windows Details fields for each EXE."""
    strings = {"CompanyName": "Dimitris L.", "FileDescription": name.replace("_", " "),
               "FileVersion": VERSION, "InternalName": name, "OriginalFilename": name + ".exe",
               "ProductName": "LRC Bulk Finder", "ProductVersion": VERSION}
    items = ", ".join(f"StringStruct({k!r}, {v!r})" for k,v in strings.items())
    path = DIST / (name + ".version")
    path.write_text(
        "VSVersionInfo(ffi=FixedFileInfo(filevers=(3,0,0,0), prodvers=(3,0,0,0), "
        "mask=0x3f, flags=0, OS=0x40004, fileType=1, subtype=0, date=(0,0)), "
        f"kids=[StringFileInfo([StringTable('040904b0',[{items}])]), "
        "VarFileInfo([VarStruct('Translation', [1033,1200])])])", encoding="utf-8")
    return str(path)


def build_one(name, entry, collect, imports):
    icon = "assets/lrc.ico"
    cmd = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
           "--onefile", "--noupx", "--name", name, "--icon", icon,
           "--version-file", version_file(name)]
    if name == GUI:
        cmd.extend(["--windowed", "--add-data", icon + os.pathsep + "assets"])
    else:
        cmd.append("--console")
    for package in ("syncedlyrics", "mutagen", "send2trash", *collect):
        cmd.extend(["--collect-all", package])
    for module in (*SHARED, *imports):
        cmd.extend(["--hidden-import", module])
    subprocess.run([*cmd, entry], cwd=ROOT, check=True)


def build():
    if sys.platform != "win32" or sys.maxsize < 2**32:
        raise SystemExit("Build on 64-bit Windows with 64-bit Python.")
    DIST.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "BUILD_GREEK_LEXICON_DB.py"], cwd=ROOT, check=True)
    build_one(GUI, "LRC_Control_Center.py", ("soundfile", "pygame", "tkinterdnd2", "screeninfo", "PIL"),
              ("vlc", "candidate_review_v3", "v300_candidate_compare_gui", "lyric_sync_lab",
               "tooltip_help", "ui_locale", "ui_appearance", "ui_translations", "v245_features",
               "v245_gui", "v250_gui", "v260_studio_gui", "v270_gui", "v280_karaoke_gui",
               "v290_smart_gui", "v270_vlc", "v270_waveform", "v260_player"))
    build_one(WORKER, "run_saved_profile.py", (), ("auto_install_lrclib_database",))


def notices():
    """Keep package versions, upstream links and installed license texts."""
    parts = ["The MIT license in LICENSE covers the project source. Third-party components "
             "retain their own licenses. The build environment is listed below.\n",
             "Python " + sys.version + " · https://www.python.org/\n"]
    license_file = Path(sys.base_prefix) / "LICENSE.txt"
    if license_file.is_file():
        parts.append(license_file.read_text(encoding="utf-8", errors="replace"))
    for package in sorted(metadata.distributions(), key=lambda p:p.metadata["Name"].lower()):
        name = package.metadata["Name"]
        parts.append(f"\n--- {name} {package.version} ---\nhttps://pypi.org/project/{name}/{package.version}/")
        for path in package.files or ():
            if ".dist-info/" not in str(path) or not re.match("license|notice|copying", path.name, re.I):
                continue
            doc = Path(package.locate_file(path))
            if doc.is_file():
                parts.append(doc.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(parts)


def package():
    if DISPLAY_VERSION != "3.0.0" or VERSION != ENGINE_VERSION or VERSION != DISPLAY_VERSION:
        raise ValueError("Check the GUI and worker versions")
    sha = os.environ.get("GITHUB_SHA") or subprocess.check_output(
        ["git","rev-parse","HEAD"], cwd=ROOT, text=True).strip()
    if not re.fullmatch("[0-9a-f]{40}", sha):
        raise ValueError("Invalid source revision")
    info = {"version": VERSION, "source_commit": sha, "platform": "Windows x64",
            "launcher": GUI+".exe", "worker": WORKER+".exe"}
    out = DIST / NAME
    inputs = {n:ROOT/n for n in DATA}
    for exe in (GUI+".exe", WORKER+".exe"):
        inputs[exe] = DIST/exe
        with inputs[exe].open("rb") as f:
            if f.read(2) != b"MZ":
                raise ValueError(f"Invalid executable {exe}")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for name, path in inputs.items():
            if not path.is_file() or path.is_symlink() or not path.stat().st_size:
                raise ValueError("Missing or invalid asset " + name)
            z.write(path, name)
        z.writestr("BUILD_INFO.json", json.dumps(info, indent=2)+"\n")
        z.writestr("THIRD_PARTY.txt", notices().encode("utf-8"))
    with zipfile.ZipFile(out) as z:
        if z.testzip() is not None or len(z.namelist()) != len(inputs)+2:
            raise RuntimeError("Archive verification failed")
        if set(z.namelist()) != set(inputs) | {"BUILD_INFO.json","THIRD_PARTY.txt"}:
            raise RuntimeError("Unexpected files")
        if VERSION not in z.read("START_HERE.txt").decode("utf-8-sig"):
            raise ValueError("Stale guide")
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    out.with_suffix(".zip.sha256").write_text(f"{digest}  {out.name}\n", encoding="ascii", newline="\n")
    print("Verified", out.name, digest, out.stat().st_size)


if __name__ == "__main__":
    build()
    package()
