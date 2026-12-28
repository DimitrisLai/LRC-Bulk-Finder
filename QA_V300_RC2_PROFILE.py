"""Exercise the actual standalone worker with a tiny, local-only test profile."""
import csv
import os
import sqlite3
import subprocess
import sys
import tempfile
import wave
from contextlib import closing
from pathlib import Path

from TEST_OFFLINE_FOLDER_V2_1_15 import fixture
from search_profiles import save_profiles


def check_worker(command):
    with tempfile.TemporaryDirectory() as temp:
        base=Path(temp)
        music=base/"Μουσική s háčky"
        music.mkdir()
        (music/"00 broken.mp3").write_bytes(b"broken")
        track=music/"Tester - Hello.wav"
        with wave.open(str(track),"wb") as stream:
            stream.setparams((1,1,8000,0,"NONE","uncompressed"))
            stream.writeframes(b"\x80"*(180*8000))
        db=fixture(base)
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("UPDATE lyrics SET synced_lyrics=?",
                         ("[00:02.00][00:10.00] Δοκιμή\n[01:00.00] Test\n[02:59.00] Τέλος\n",))
        profiles=base/"profiles.json"
        config=dict(folder=str(music), database=str(db), action="4",
                    greek=False, musicbrainz=False, limit="a")
        save_profiles({"Good":config, "Bad":dict(config,database=str(base/"missing.sqlite3"))},profiles)
        originals={p:p.read_bytes() for p in (db,track,profiles)}
        env=dict(os.environ, APPDATA=str(base))
        def run(name):
            return subprocess.run([*command,"--profile",name,"--profiles-path",str(profiles)],
                                  cwd=base,env=env,capture_output=True,timeout=90)
        bad=run("Bad")
        assert bad.returncode==2 and b"missing.sqlite3" in bad.stderr, (bad.stdout,bad.stderr)
        assert not list(music.glob("*.lrc"))
        ok=run("Good")
        assert ok.returncode==0,(ok.stdout,ok.stderr)
        with (music/"LRC_Offline_Only_Report_v2_1_15.csv").open(encoding="utf-8-sig") as file:
            assert sorted(row["outcome"] for row in csv.DictReader(file))==["ERROR","SAVED"]
        out=track.with_suffix(".lrc").read_text(encoding="utf-8")
        assert out.startswith("[00:02.00] Δοκιμή\n[00:10.00] Δοκιμή\n"),out
        assert all(p.read_bytes()==body for p,body in originals.items())
        print("PASS standalone worker: invalid path blocked, broken MP3 isolated, Unicode WAV matched, chorus expanded, originals unchanged")


if __name__=="__main__":
    check_worker([str(Path(sys.argv[1]).resolve())])
