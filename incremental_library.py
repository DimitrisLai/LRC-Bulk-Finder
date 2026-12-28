"""v2.4 incremental library manifest and conservative metadata reuse.

Metadata files only. No changes to audio, tags, lyrics, or search history.
Never use stale metadata after the file's size/mtime change.
"""
from __future__ import annotations
from pathlib import Path
import os
import sqlite3
from stop_control import check_stop
from startup_io import observed_read, SCAN_SECONDS

AUDIO_EXTENSIONS=frozenset({".mp3",".flac",".m4a",".mp4",".ogg",".opus",".wav"})

def audio_files(folder,recursive=True,*,progress=None,timeout_seconds=SCAN_SECONDS):
    def scan(update,check):
        pending=[Path(folder)]
        found=[]
        entries=directories=0
        while pending:
            check()
            current=pending.pop()
            with os.scandir(current) as files:
                for entry in files:
                    check()
                    entries+=1
                    if entry.is_dir(follow_symlinks=False):
                        if recursive:pending.append(Path(entry.path))
                    elif Path(entry.name).suffix.casefold() in AUDIO_EXTENSIONS and entry.is_file():
                        found.append(Path(entry.path))
                    if entries%250==0:update(entries=entries,directories=directories,audio=len(found))
            directories+=1
        check()
        update(entries=entries,directories=directories,audio=len(found))
        found.sort(key=lambda p:str(p).casefold())
        check()
        return found
    return observed_read("PREFLIGHT ENUMERATION",scan,seconds=timeout_seconds,progress=progress)

def safe_audio_files(folder,recursive=True,*,progress=None,timeout_seconds=SCAN_SECONDS):
    """Do not guess which audio file should own a colliding .lrc sidecar."""
    candidates=audio_files(folder,recursive,progress=progress,timeout_seconds=timeout_seconds)
    counts={}
    def sidecar_key(path):
        # scandir gives the on-disk spelling of each parent. Two distinct album
        # folders may fold to the same text (for example, Strasse and Straße).
        return str(path.parent), path.stem.casefold()

    for path in candidates:
        check_stop()
        key=sidecar_key(path)
        counts[key]=counts.get(key,0)+1
    safe=[p for p in candidates if counts[sidecar_key(p)]==1]
    collisions=[p for p in candidates if counts[sidecar_key(p)]>1]
    return safe,collisions

class IncrementalLibrary:
    def __init__(self,folder):
        self.folder=Path(folder).resolve()
        self.database=self.folder/"LRC_Incremental_Library_v2_4.sqlite3"
        self._batch=False
        self.stats={"new":0,"changed":0,"unchanged":0,"removed":0,
                    "metadata_hits":0,"metadata_misses":0}
        self._inventoried=set()
        self.connection=sqlite3.connect(self.database,timeout=15)
        try:
            self._initialize_schema()
        except BaseException:
            # The caller cannot close a failed constructor. Release the
            # handle immediately, including on cancellation, before fallback.
            self.connection.close()
            raise

    def _initialize_schema(self):
        self.connection.execute("PRAGMA busy_timeout=15000")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS files (
            path TEXT PRIMARY KEY, size INTEGER NOT NULL, mtime_ns INTEGER NOT NULL,
            has_lrc INTEGER NOT NULL, title TEXT, artist TEXT, album TEXT,
            duration REAL, metadata_ready INTEGER NOT NULL DEFAULT 0, file_identity TEXT)""")
        # Older rows have no reliable file identity. Refresh them on first use
        # only, rather than trusting reused size and timestamp after replacement.
        if 'file_identity' not in {r[1] for r in self.connection.execute("PRAGMA table_info(files)")}:
            self.connection.execute("ALTER TABLE files ADD COLUMN file_identity TEXT")
        self.connection.commit()

    def inventory(self,paths):
        self._inventoried=set()
        for p in paths:
            check_stop()
            path=Path(p)
            try:stat=path.stat()
            except OSError:continue
            key=str(path.resolve())
            self._inventoried.add(key)
            sidecar=int(path.with_suffix(".lrc").is_file())
            old=self.connection.execute(
                "SELECT size,mtime_ns,has_lrc FROM files WHERE path=?",(key,)).fetchone()
            if old is None:
                self.stats["new"]+=1
                self.connection.execute(
                    "INSERT INTO files(path,size,mtime_ns,has_lrc) VALUES(?,?,?,?)",
                    (key,stat.st_size,stat.st_mtime_ns,sidecar))
            elif old!=(stat.st_size,stat.st_mtime_ns,sidecar):
                self.stats["changed"]+=1
                self.connection.execute(
                    """UPDATE files SET size=?,mtime_ns=?,has_lrc=?,
                        metadata_ready=CASE WHEN size=? AND mtime_ns=?
                        THEN metadata_ready ELSE 0 END WHERE path=?""",
                    (stat.st_size,stat.st_mtime_ns,sidecar,
                     stat.st_size,stat.st_mtime_ns,key))
            else:
                self.stats["unchanged"]+=1
        self.connection.commit()
        # Removed files only within the folder; don't erase another subfolder
        # that was intentionally excluded by recursive=False.
        return dict(self.stats)

    def begin_preflight(self):
        self._batch=True

    def finish_preflight(self):
        self._batch=False
        self.connection.commit()

    @staticmethod
    def _identity(stat):
        return f"{stat.st_dev}:{stat.st_ino}:{stat.st_ctime_ns}"

    def metadata(self,path,parser):
        path=Path(path)
        stat=path.stat()
        key=str(path.resolve())
        identity=self._identity(stat)
        row=self.connection.execute(
            """SELECT title,artist,album,duration,size,mtime_ns,metadata_ready,file_identity,has_lrc
               FROM files WHERE path=?""",(key,)).fetchone()
        if row and row[6] and row[4]==stat.st_size and row[5]==stat.st_mtime_ns and row[7]==identity:
            if self._batch and row[8]:
                # Online preflight has already filtered out existing sidecars.
                self.connection.execute("UPDATE files SET has_lrc=0 WHERE path=?",(key,))
            self.stats["metadata_hits"]+=1
            return row[0],row[1],row[2],row[3]
        value=parser(path)
        after=path.stat()
        if (self._identity(after),after.st_size,after.st_mtime_ns)!=(identity,stat.st_size,stat.st_mtime_ns):
            raise OSError("Audio changed while reading metadata")
        self.stats["metadata_misses"]+=1
        self.connection.execute(
            """INSERT INTO files(path,size,mtime_ns,has_lrc,title,artist,album,duration,metadata_ready,file_identity)
               VALUES(?,?,?,?,?,?,?,?,1,?)
               ON CONFLICT(path) DO UPDATE SET size=excluded.size,mtime_ns=excluded.mtime_ns,
                   has_lrc=excluded.has_lrc,title=excluded.title,artist=excluded.artist,
                   album=excluded.album,duration=excluded.duration,metadata_ready=1,
                   file_identity=excluded.file_identity""",
            (key,stat.st_size,stat.st_mtime_ns,int(path.with_suffix(".lrc").exists()),*value,identity))
        if not self._batch or self.stats["metadata_misses"]%100==0:
            self.connection.commit()
        return value

    def close(self):
        self.connection.close()
