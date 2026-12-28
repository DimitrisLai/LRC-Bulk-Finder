"""Offline regression tests for the seven independent release-review findings.

Only generated WAVs, fake provider responses and private temporary folders.
The controller test exercises a real worker and Tcl state without opening Tk.
"""
import contextlib
import csv
import io
import json
import os
from pathlib import Path
import queue
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock
import wave

import LRC_Bulk_Finder as engine
import run_saved_profile as worker
from search_profiles import save_profiles
from search_checkpoint import SearchCheckpoint
from incremental_library import IncrementalLibrary
from v297_provider_intelligence import benchmark, select_sample

TEXT="[00:00.10] One\n[00:00.50] Two\n[00:00.90] Three\n"
LONG="[00:02.00] One\n[00:40.00] Two\n[02:58.00] Three\n"


def make_audio(path, count=8000):
    with wave.open(str(path),"wb") as out:
        out.setparams((1,1,8000,0,"NONE","uncompressed"))
        out.writeframes(bytes(count))
    return path


class TestPack(unittest.TestCase):
    def setUp(self):
        stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        self.root=Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.folder=self.root/"Μουσική Test"
        self.folder.mkdir()
        self.wav=make_audio(self.folder/"Test - Signal.wav")
        self.profiles=self.root/"profiles.json"
        stack.enter_context(mock.patch.dict(os.environ,APPDATA=str(self.root/"appdata")))
        for key in ("LRC_STOP_FILE","LRC_SESSION_ID","LRC_SELECTED_TRACKS_FILE"):
            os.environ.pop(key,None)
        for key in ("ACTIVE_PROVIDERS","LIBRARY_INDEX","LOCAL_LRCLIB","COOLDOWN_PATH",
                    "LRCLIB_ACTIVE_DEADLINE","HISTORY_PATH"):
            if hasattr(engine,key):
                stack.enter_context(mock.patch.object(engine,key,None))
        for key in ("HISTORY_ENABLED","G2G_ENABLED","MB_ENABLED","GREEK_MODE",
                    "COMPLETE_FIRST_PASS","STAGED_ONLINE_MODE","LRCLIB_503_RETRY_AT",
                    "LRCLIB_503_STREAK","LRCLIB_LAST_FINISHED"):
            stack.enter_context(mock.patch.object(engine,key,False))
        for key in ("blocked","errors","COOLDOWN_UNTIL","PROVIDER_RECOVERY_AT",
                    "PROVIDER_ERROR_STREAK","next_available"):
            stack.enter_context(mock.patch.object(engine,key,type(getattr(engine,key))()))
        stack.enter_context(mock.patch.object(engine,"configure_lrclib_contact",return_value=True))
        stack.enter_context(mock.patch.object(engine,"configure_local_lrclib",return_value=None))
        # Fail locally if these tests ever attempt to contact an external service.
        stack.enter_context(mock.patch("socket.getaddrinfo",side_effect=AssertionError("network")))
        self.capture=stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        self.args=["--benchmark","--benchmark-folder",str(self.folder),
                   "--benchmark-pack","1","--benchmark-mode","fast","--benchmark-sample","5"]

    def profile(self,limit="a",exclusions=("Unison",)):
        save_profiles({"Test":dict(folder=str(self.folder),action="1",greek=False,
             musicbrainz=False,local_ai=False,provider_mode="fast",provider_pack="1",
             provider_exclusions=list(exclusions),history=False,incremental=True,
             recovery_wait=False,limit=limit,exact_fallback=False,database="")},self.profiles)

    def run_search(self):
        worker.run_profile("Test",self.profiles)

    def test_f1_matching_descriptors_and_rejection_controls(self):
        title="Demo Song [Alpha Remix]"
        for label in ("[Alpha Remix]","(Alpha Remix)","- Alpha Remix","– Alpha Remix","— Alpha Remix"):
            self.assertTrue(engine.acceptable(title,"Tester",180,"Demo Song "+label,
                                              "Tester",180,LONG)[0],label)
        for other in ("[Beta Remix]","(Beta Remix)","- Beta Remix","[Club Edit]",""):
            self.assertFalse(engine.acceptable(title,"Tester",180,"Demo Song "+other,
                                               "Tester",180,LONG)[0],other)
        self.assertFalse(engine.acceptable(title,"Tester",180,title,"Tester",187,LONG)[0])

    def test_f2_retry_partial_preserves_candidate_and_stops_after_complete(self):
        self.profile()
        def candidate(title,artist,album,duration,review):
            review.add("LRCLIB",title,artist,"needs review",TEXT)
        with mock.patch.object(engine,"provider_lrclib",side_effect=candidate), \
             mock.patch.object(engine,"provider_synclrc",side_effect=engine.ProviderFailure("HTTP 503: test")):
            self.run_search()
        self.assertIn("REVIEW_PARTIAL",self.capture.getvalue())
        first=engine.candidate_path(self.wav)
        body=first.read_bytes()
        engine.PROVIDER_RECOVERY_AT.clear()
        engine.PROVIDER_ERROR_STREAK.clear()
        with mock.patch.object(engine,"provider_lrclib",side_effect=candidate), \
             mock.patch.object(engine,"provider_synclrc",return_value=engine.Hit(TEXT,"SyncLRC","ok","ORIGINAL",True)) as restored:
            self.run_search()
            self.assertEqual(restored.call_count,1)
        self.assertTrue(self.wav.with_suffix(".lrc").exists())
        self.assertEqual(first.read_bytes(),body)
        self.assertEqual(list(self.folder.glob("*.candidate*.lrc")),[first])

    def test_f2_replay_only_complete_misses(self):
        ck=SearchCheckpoint(self.folder,"test","same")
        for status in ("NOT_FOUND_PARTIAL","REVIEW_PARTIAL","NOT_FOUND","REVIEW_AVAILABLE"):
            ck.save(self.wav,1,status,"sample",set(),False,[],[],[],[])
            previous=SearchCheckpoint(self.folder,"test","same").get(self.wav,1)
            self.assertEqual(previous is None,status.endswith("_PARTIAL"))

    def test_f3_bound_twenty_cold_zero_warm_one_changed(self):
        for i in range(24):
            make_audio(self.folder/("Test - Song %02d.wav"%i))
        self.profile("20")
        counts=[]
        with mock.patch.object(engine,"provider_lrclib",return_value=None), \
             mock.patch.object(engine,"provider_synclrc",return_value=None):
            for attempt in range(3):
                if attempt==2:
                    make_audio(self.wav,12000)
                with mock.patch.object(engine,"_read_audio_info",wraps=engine._read_audio_info) as reader:
                    self.run_search()
                    counts.append(reader.call_count)
        self.assertEqual(counts,[20,0,1])
        with contextlib.closing(sqlite3.connect(self.folder/"LRC_Incremental_Library_v2_4.sqlite3")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*),SUM(metadata_ready) FROM files").fetchone(),(20,20))
        print("Metadata reads with limit 20:",counts,file=sys.stderr)

    def test_f3_legacy_index_and_same_size_replacement(self):
        path=self.folder/"LRC_Incremental_Library_v2_4.sqlite3"
        with contextlib.closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE files (path TEXT PRIMARY KEY, size INTEGER, mtime_ns INTEGER, has_lrc INTEGER, title TEXT, artist TEXT, album TEXT, duration REAL, metadata_ready INTEGER DEFAULT 0)")
            db.commit()
        cache=IncrementalLibrary(self.folder)
        self.addCleanup(cache.close)
        st=self.wav.stat()
        parser=mock.Mock(side_effect=[("Old","A","",1),("New","A","",1)])
        cache.metadata(self.wav,parser)
        replacement=make_audio(self.root/"New.wav")
        os.utime(replacement,ns=(st.st_atime_ns,st.st_mtime_ns))
        os.replace(replacement,self.wav)
        self.assertEqual(cache.metadata(self.wav,parser)[0],"New")
        self.wav.unlink()
        with self.assertRaises(FileNotFoundError):
            cache.metadata(self.wav,parser)

    def test_f3_cache_failure_does_not_break_ordinary_reads(self):
        (self.folder/"LRC_Incremental_Library_v2_4.sqlite3").write_bytes(b"broken sqlite")
        self.profile()
        with mock.patch.object(engine,"provider_lrclib",return_value=None) as called, \
             mock.patch.object(engine,"provider_synclrc",return_value=None):
            self.run_search()
        called.assert_called_once()
        self.assertIn("Incremental index unavailable",self.capture.getvalue())

    def test_f3_corrupt_index_releases_connection_before_cleanup(self):
        path=self.folder/"LRC_Incremental_Library_v2_4.sqlite3"
        path.write_bytes(b"broken sqlite")
        # Retain the real connection. A garbage collection or POSIX unlink
        # must not hide a leak that would lock the file on Windows.
        connection=sqlite3.connect(path)
        self.addCleanup(connection.close)
        with mock.patch("incremental_library.sqlite3.connect",return_value=connection):
            with self.assertRaises(sqlite3.DatabaseError) as caught:
                IncrementalLibrary(self.folder)
        if hasattr(caught.exception,"sqlite_errorcode"):  # Python 3.11+
            self.assertEqual(caught.exception.sqlite_errorcode,sqlite3.SQLITE_NOTADB)
        with self.assertRaises(sqlite3.ProgrammingError):
            connection.cursor()
        self.assertEqual(path.read_bytes(),b"broken sqlite")
        moved=path.rename(self.folder/"damaged-copy.sqlite3")
        with contextlib.closing(IncrementalLibrary(self.folder)) as cache:
            self.assertEqual(cache.inventory([self.wav])["new"],1)
        path.unlink()
        moved.unlink()

    def test_f3_commit_error_or_interrupt_releases_connection(self):
        for error in (sqlite3.OperationalError("commit failed"),KeyboardInterrupt()):
            with self.subTest(error=type(error).__name__):
                conn=mock.MagicMock(spec=sqlite3.Connection)
                conn.commit.side_effect=error
                with mock.patch("incremental_library.sqlite3.connect",return_value=conn):
                    with self.assertRaises(type(error)) as caught:
                        IncrementalLibrary(self.folder)
                self.assertIs(caught.exception,error)
                conn.close.assert_called_once_with()

    def test_f4_seven_damaged_formats_and_cancellation(self):
        for ext,header in {"mp3":b"bad","flac":b"fLaC\x00","wav":b"RIFF\x10\0\0\0WAVE",
              "ogg":b"OggS"+bytes(24),"opus":b"OggS"+bytes(24),
              "mp4":b"\x00\x00\x00\x18ftypisom"+bytes(12),
              "m4a":b"\x00\x00\x00\x18ftypM4A "+bytes(12)}.items():
            bad=self.folder/("Corrupt."+ext)
            bad.write_bytes(header)
            with self.subTest(ext=ext):
                self.assertEqual(select_sample(self.folder,1,files=[bad,self.wav])[0][0],self.wav)
                self.assertEqual(bad.read_bytes(),header)
        for exception in (KeyboardInterrupt,SystemExit):
            with self.assertRaises(exception):
                select_sample(self.folder,1,files=[self.wav],read_info=mock.Mock(side_effect=exception))

    def gui_state(self,language):
        import tkinter as tk
        from LRC_Control_Center import ControlCenter
        from ui_locale import GuiLocale
        app=ControlCenter.__new__(ControlCenter)
        app.master=None
        app.tk=tk.Tcl().tk
        app._w="."
        app.gui_locale=GuiLocale(language)
        app._locale_is_refreshing=False
        app._status_vars={}
        app.messages=queue.Queue()
        app.after=mock.Mock()
        app.stop_requested=app._stop_kill_attempted=app.benchmark_stop_requested=False
        app._benchmark_error=app._benchmark_report=""
        app.benchmark_start_button=mock.Mock()
        app.benchmark_stop_button=mock.Mock()
        app.benchmark_tree=mock.Mock()
        app.benchmark_tree.get_children.return_value=()
        app._append_log_line=mock.Mock()
        for key in ("benchmark_status","phase","progress_text","sync_status","preset_description"):
            setattr(app,key,tk.StringVar(master=app,value=""))
        app._init_language_status_tracking()
        return app

    def test_f5_real_bad_only_worker_to_controller_in_both_languages(self):
        self.wav.unlink()
        bad=self.folder/"Broken.mp3"
        bad.write_bytes(b"broken audio")
        for language,phrase in (("en","No eligible songs"),("el","Δεν βρέθηκε αναγνώσιμο")):
            app=self.gui_state(language)
            with subprocess.Popen([sys.executable,str(Path(worker.__file__).resolve()),*self.args],
                    stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding="utf-8",
                    cwd=self.root) as proc:
                app.benchmark_process=proc
                app._read_benchmark_process(proc)
                self.assertEqual(proc.wait(timeout=10),2)
                app._poll()
            self.assertIn(phrase,app.benchmark_status.get())
            self.assertIn("BENCHMARK ERROR:",str(app._append_log_line.call_args_list))
            self.assertIsNone(app.benchmark_process)
            app.benchmark_start_button.configure.assert_called_with(state="normal")
            app.benchmark_stop_button.configure.assert_called_with(state="disabled")
            self.assertFalse(app._benchmark_report)
            self.assertEqual(list(self.folder.iterdir()),[bad])

    def test_f5_report_error_and_stop_do_not_claim_success(self):
        app=self.gui_state("en")
        app._benchmark_line("BENCHMARK REPORT: "+str(self.root/"absent.csv"))
        app._benchmark_done(0)
        self.assertIn("could not be opened",app.benchmark_status.get())
        app=self.gui_state("el")
        app._benchmark_done(130)
        self.assertIn("διακόπηκε",app.benchmark_status.get())
        self.assertNotIn(".csv",app.benchmark_status.get())

    def test_f6_exit_codes_and_partial_report(self):
        with mock.patch("stop_control.check_stop",side_effect=KeyboardInterrupt):
            self.assertEqual(worker.main(self.args),130)
        with mock.patch.object(engine,"search_song",side_effect=KeyboardInterrupt):
            self.assertEqual(worker.main(self.args),130)
        report=next((self.root/"appdata").rglob("*.csv"))
        with report.open(encoding="utf-8-sig") as file:
            self.assertTrue(all(r["stopped_early"]=="1" for r in csv.DictReader(file)))
        with mock.patch.object(engine,"search_song",return_value=(None,"NOT_FOUND","",[])):
            self.assertEqual(worker.main(self.args),0)

    def test_f7_no_library_writes_and_429_respected_on_restart(self):
        before={p.name:p.read_bytes() for p in self.folder.iterdir()}
        failure=engine.ProviderFailure("HTTP 429: busy",rate_limit=True,retry_after="120")
        with mock.patch.object(engine,"provider_lrclib",side_effect=failure) as provider:
            benchmark(self.folder,"1","fast",["SyncLRC","Unison"],5)
            provider.assert_called_once()
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.folder.iterdir()})
        self.assertTrue(engine.COOLDOWN_PATH.is_relative_to(self.root/"appdata"))
        self.assertGreater(json.loads(engine.COOLDOWN_PATH.read_text())["LRCLIB"],time.time())
        engine.blocked.clear()
        engine.COOLDOWN_UNTIL.clear()
        self.profile()
        with mock.patch.object(engine,"provider_lrclib",return_value=None) as provider, \
             mock.patch.object(engine,"provider_synclrc",return_value=None) as second:
            self.run_search()
            provider.assert_not_called()
            second.assert_called_once()
        self.assertIn("NOT_FOUND_PARTIAL",self.capture.getvalue())

    def test_f7_existing_cooldown_is_honored_without_editing_it(self):
        legacy=self.folder/"LRC_Provider_Cooldowns.json"
        old=json.dumps({"LRCLIB":time.time()+500,"SyncLRC":time.time()-1})
        legacy.write_text(old)
        engine.load_library_cooldowns(self.folder)
        self.assertIn("LRCLIB",engine.blocked)
        self.assertNotIn("SyncLRC",engine.blocked)
        engine.record_rate_limit("SyncLRC","60")
        self.assertEqual(legacy.read_text(),old)
        self.assertEqual(set(json.loads(engine.COOLDOWN_PATH.read_text())),{"SyncLRC","LRCLIB"})


if __name__=="__main__":
    unittest.main(verbosity=2)
