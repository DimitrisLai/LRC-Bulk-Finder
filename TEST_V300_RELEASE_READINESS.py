"""Regression tests for saved lyrics, interrupted writes and offline batch scans."""
import csv
import errno
import io
import os
import tempfile
import unittest
import wave
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from TEST_OFFLINE_FOLDER_V2_1_15 import fixture
import LRC_Bulk_Finder as engine
from lrclib_local import LocalLRCLIB
from review_candidates_gui import explicitly_promote, preview_candidate
from search_checkpoint import SearchCheckpoint


class ReleaseReadinessTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.audio = self.root / "Artist - Track.mp3"
        self.audio.write_bytes(b"original")
        self.lyrics = "[00:01.00] Αθήνα\n[00:02.00] Δεύτερη\n[00:03.00] Τρίτη\n"

    def test_offline_scan_continues_past_real_unreadable_mp3(self):
        music = self.root / "music"
        music.mkdir()
        (music / "00 unreadable.mp3").write_bytes(b"missing MPEG audio frames")
        with wave.open(str(music / "Tester - Hello.wav"), "wb") as out:
            out.setparams((1, 1, 8000, 0, "NONE", "uncompressed"))
            out.writeframes(bytes(180 * 8000))
        with patch.multiple(engine, LOCAL_LRCLIB=LocalLRCLIB(fixture(self.root)),
                            LIBRARY_INDEX=None, G2G_TOOL=None, GREEK_MODE=False,
                            G2G_ENABLED=False, MB_ENABLED=False, HISTORY_ENABLED=False,
                            ACTIVE_PROVIDERS=None, ACTIVE_HTTP_TRACE=None), \
             patch.dict(os.environ, {"LRC_INCREMENTAL": "0"}), \
             patch("builtins.input", side_effect=["n", "n", "a", "y"]), \
             patch.object(engine, "direct_get", side_effect=AssertionError("unexpected HTTP")), \
             redirect_stdout(io.StringIO()):
            engine.run_offline_lrclib_folder(music)
        with (music / "LRC_Offline_Only_Report_v2_1_15.csv").open(encoding="utf-8-sig") as file:
            self.assertEqual([r["outcome"] for r in csv.DictReader(file)], ["ERROR", "SAVED"])
        self.assertTrue((music / "Tester - Hello.lrc").is_file())

    def test_saved_lrc_expands_repeated_chorus_without_duplicate_times(self):
        lyric = "\ufeff[offset:+250]\n[00:01][00:05.00][00:05.00] Chorus\n[00:06] Next\n[00:07] End"
        engine.save_hit(self.audio, engine.Hit(lyric, "test", "confirmed", verified=True))
        self.assertEqual(self.audio.with_suffix(".lrc").read_text(encoding="utf-8"),
                         "[00:01.25] Chorus\n[00:05.25] Chorus\n[00:06.25] Next\n[00:07.25] End\n")

    def test_approved_cp1253_candidate_preserves_song_and_lyric_bytes(self):
        raw = self.lyrics.replace("\n", "\r\n").encode("cp1253")
        candidate = self.audio.with_suffix(".candidate.lrc")
        candidate.write_bytes(raw)
        self.assertIn("Αθήνα", preview_candidate(candidate))
        self.assertEqual(explicitly_promote(candidate, approved=True)[0], "PROMOTED")
        self.assertEqual(self.audio.with_suffix(".lrc").read_bytes(), b"[00:00.00] candidate\r\n" + raw)
        self.assertEqual(self.audio.read_bytes(), b"original")

    def test_failed_writes_leave_neither_installed_nor_candidate_lyrics(self):
        open_file = Path.open

        def full_disk(path, mode="r", *args, **kwargs):
            stream = open_file(path, mode, *args, **kwargs)
            if "x" in mode:
                write = stream.write

                def fail_after_prefix(data):
                    write(data[:5])
                    stream.flush()
                    raise OSError(errno.ENOSPC, "simulated full disk")

                stream.write = fail_after_prefix
            return stream

        review = engine.CandidateReview()
        review.add("test", "Track", "Artist", "review", self.lyrics)
        with patch.object(Path, "open", full_disk), patch.object(engine, "record_created_file") as journal:
            with self.assertRaises(OSError):
                engine.save_hit(self.audio, engine.Hit(self.lyrics, "test", "confirmed", verified=True))
            self.assertFalse(self.audio.with_suffix(".lrc").exists())
            rows = engine.export_review_candidates(self.audio, 1, review)
            self.assertEqual(rows[0][-1], "")
            journal.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [self.audio])
        engine.save_hit(self.audio, engine.Hit(self.lyrics, "test", "confirmed", verified=True))
        self.assertEqual(self.audio.with_suffix(".lrc").read_text(encoding="utf-8"), self.lyrics)

    def test_file_created_while_writing_wins_without_being_overwritten(self):
        target = self.audio.with_suffix(".lrc")
        sync = os.fsync

        def concurrent_save(fd):
            self.assertFalse(target.exists())
            target.write_bytes(b"existing final")
            sync(fd)

        with patch.object(os, "fsync", concurrent_save):
            with self.assertRaises(FileExistsError):
                engine.save_hit(self.audio, engine.Hit(self.lyrics, "test", "confirmed", verified=True))
        self.assertEqual(target.read_bytes(), b"existing final")
        self.assertEqual(set(self.root.iterdir()), {self.audio, target})

    @unittest.skipIf(os.name == "nt", "Windows uses a no-replace rename")
    def test_removable_volume_without_hard_links_can_still_save_once(self):
        target = self.audio.with_suffix(".lrc")
        hit = engine.Hit(self.lyrics, "test", "confirmed", verified=True)
        with patch.object(os, "link", side_effect=OSError(errno.EOPNOTSUPP, "no hard links")):
            engine.save_hit(self.audio, hit)
            with self.assertRaises(FileExistsError):
                engine.save_hit(self.audio, hit)
        self.assertEqual(target.read_text(encoding="utf-8"), self.lyrics)

    def test_new_run_retries_deferred_work_and_reuses_completed_misses(self):
        state = SearchCheckpoint(self.root, "2.9.9", "same-settings")
        other = self.root / "other.mp3"
        other.touch()
        for track, status in [(self.audio, "DEFERRED_RATE_LIMIT"), (other, "NOT_FOUND")]:
            state.save(track, 1, status, "reason", set(), False, [], [], [], [])
        reopened = SearchCheckpoint(self.root, "2.9.9", "same-settings")
        self.assertIsNone(reopened.get(self.audio, 1))
        self.assertEqual(reopened.get(other, 1)["status"], "NOT_FOUND")
