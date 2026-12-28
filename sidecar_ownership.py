"""Protect audio primaries even when they have candidate-shaped names.

Use actual names in one folder, including upper-case extensions. Reserve the
audio stem even for broken symlinks. Folder snapshots are intentionally local
to a single operation. Refresh before removing or moving any candidate.
"""
from pathlib import Path
import os

from incremental_library import AUDIO_EXTENSIONS


class SidecarSpace:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.audio = {}
        self.lyrics = set()
        with os.scandir(folder) as entries:
            for entry in entries:
                stem, ext = os.path.splitext(entry.name)
                ext = ext.casefold()
                if ext in AUDIO_EXTENSIONS:
                    self.audio.setdefault(stem.casefold(), []).append(self.folder / entry.name)
                elif ext == ".lrc":
                    self.lyrics.add(entry.name.casefold())

    def reserved(self, path):
        if path.parent != self.folder:
            raise ValueError("Sidecar belongs to another folder")
        return path.stem.casefold() in self.audio

    def occupied(self, path):
        return self.reserved(path) or path.name.casefold() in self.lyrics

    def audio_for(self, stem):
        return [p for p in self.audio.get(stem.casefold(), ()) if p.is_file()]


def protected(path):
    """Fail closed if we cannot establish candidate ownership."""
    path = Path(path)
    try:
        return path.is_symlink() or SidecarSpace(path.parent).reserved(path)
    except OSError:
        return True
