"""Release-candidate regressions. Temporary folders, no network or display."""
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from pathlib import Path
from unittest import mock

import TEST_STABILITY_V2_1_21 as stages
from TEST_OFFLINE_FOLDER_V2_1_15 import fixture
import LRC_Bulk_Finder as finder
from LRC_Control_Center import ControlCenter
from run_saved_profile import run_profile
from search_checkpoint import SearchCheckpoint
from search_profiles import save_profiles
from v245_gui import V245Mixin

GREEK = "[00:05.00] Μία δοκιμή\n[00:30.00] Δύο\n[02:59.00] Τέλος\n"


class Acceptance(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.music = self.root / "Μουσική"
        self.music.mkdir()
        self.track = self.music / "A.mp3"
        self.track.write_bytes(b"TEST AUDIO")
        self.source = self.track.with_suffix(".lrc")
        self.legacy = GREEK.replace("\n", "\r\n").encode("cp1253")
        # Restore each patch independently of the rest of the test suite.
        def apply(patch):
            patch.start()
            self.addCleanup(patch.stop)
        apply(mock.patch.object(finder, "LOCAL_LRCLIB", None))
        apply(mock.patch.object(finder, "GREEK_MODE", False))
        apply(mock.patch.object(finder, "LIBRARY_INDEX", None))
        apply(mock.patch.dict("os.environ", {"LRC_INCREMENTAL": "0"}))

    def test_timing_repair_preserves_greek_and_writes_separate_candidate(self):
        self.source.write_bytes(self.legacy)
        ui = mock.Mock(process=None)
        ui.repair_lrc.get.return_value = str(self.source)
        ui.repair_audio.get.return_value = str(self.track)
        ui.repair_offset.get.return_value = "0.5"
        ui._dialog.return_value = True
        V245Mixin._repair_preview(ui)
        V245Mixin._repair_save(ui)
        self.assertIn("[00:05.50] Μία δοκιμή", finder.candidate_path(self.track).read_text(encoding="utf-8"))
        self.assertEqual(self.source.read_bytes(), self.legacy)

    def test_classic_import_preserves_greek(self):
        self.source.write_bytes(self.legacy)
        ui = mock.Mock()
        ui._file_dialog.return_value = str(self.source)
        ControlCenter._sync_import(ui)
        ui.sync_source.insert.assert_called_once_with("1.0", GREEK)

    def test_invalid_encoding_does_not_replace_editor_contents(self):
        self.source.write_bytes(b"\x81" + self.legacy)
        ui = mock.Mock()
        ui._file_dialog.return_value = str(self.source)
        ControlCenter._sync_import(ui)
        ui.sync_source.delete.assert_not_called()
        ui._dialog.assert_called_once()

    def export(self, *bodies):
        review = finder.CandidateReview()
        for body in bodies:
            review.add("local", "Test", "Tester", "sample", body)
        with redirect_stdout(io.StringIO()):
            return [Path(row[-1]) for row in finder.export_review_candidates(self.track, 1, review)]

    def test_reversed_provider_order_reuses_both_paths(self):
        a,b = self.export(GREEK, stages.TIMED)
        self.assertEqual(self.export(stages.TIMED, GREEK, GREEK), [b,a,a])
        self.assertEqual(len(list(self.music.glob("*.lrc"))), 2)

    def test_reuse_after_gap_and_legacy_encoding(self):
        third = finder.candidate_path(self.track, 3)
        third.write_bytes(self.legacy)
        self.assertEqual(self.export(GREEK, stages.TIMED), [third, finder.candidate_path(self.track)])
        self.assertEqual(third.read_bytes(), self.legacy)

    def profile(self, database, action="4"):
        profiles = self.root / "profiles.json"
        save_profiles({"Test":dict(folder=str(self.music),action=action,database=str(database),
                      greek=False, musicbrainz=False, incremental=False)}, profiles)
        with mock.patch.object(finder, "program_folder", return_value=self.root), \
             mock.patch.object(finder, "song_info", return_value=("Hello","Tester","",180)), \
             mock.patch.object(finder, "search_song", side_effect=AssertionError("unexpected online search")), \
             redirect_stdout(io.StringIO()):
            run_profile("Test", profiles)

    def default_db(self):
        db = fixture(self.root)
        cfg = self.root / "LRCLIB_LOCAL_DB.txt"
        cfg.write_text(str(db), encoding="utf-8")
        return cfg

    def test_profile_overrides_config_but_never_rewrites_it(self):
        cfg = self.default_db()
        before = cfg.read_bytes()
        db = fixture(self.music)
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("UPDATE lyrics SET synced_lyrics=?", (GREEK,))
        self.profile(db)
        self.assertEqual(self.source.read_text(encoding="utf-8"), GREEK)
        self.assertEqual(cfg.read_bytes(), before)

    def test_explicit_db_does_not_create_global_config(self):
        self.profile(fixture(self.root))
        self.assertTrue(self.source.exists())
        self.assertFalse((self.root / "LRCLIB_LOCAL_DB.txt").exists())

    def test_blank_database_uses_config(self):
        self.default_db()
        self.profile("")
        self.assertIn("Hello world",self.source.read_text(encoding="utf-8"))

    def test_missing_explicit_database_stops_offline_modes(self):
        self.default_db()
        for action in ("4","5"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, "missing.sqlite3"):
                self.profile(self.root / "missing.sqlite3", action)
        self.assertFalse(self.source.exists())

    def test_removed_during_lookup_does_not_abort_or_save_orphan(self):
        second = self.music / "B.mp3"
        second.write_bytes(b"Second")
        def lookup(title, *args):
            if title == "A":
                self.track.unlink()
            return finder.Hit(stages.TIMED,"test","test")
        stages.StabilityTests.run_stage(self.music,lookup,mock.Mock(side_effect=AssertionError("no retry")))
        self.assertFalse(self.source.exists())
        self.assertTrue(second.with_suffix(".lrc").exists())

    def test_replaced_during_online_search_gets_no_old_candidates_or_checkpoint(self):
        def online(title, artist, album, duration, review, **kwargs):
            self.track.write_bytes(b"DIFFERENT AUDIO")
            review.add("test", title, artist, "sample", GREEK)
            return None,"REVIEW_AVAILABLE","sample",["LRCLIB=REVIEW_AVAILABLE"]
        stages.StabilityTests.run_stage(self.music,lambda *a:None,online)
        self.assertFalse(finder.candidate_path(self.track).exists())
        rows = [json.loads(row) for f in self.music.glob("LRC_Run_Checkpoint*.jsonl")
                for row in f.read_text(encoding="utf-8").splitlines()]
        self.assertFalse(any(row["round"] == 2 for row in rows))

    def test_incomplete_valid_json_does_not_hide_good_checkpoint(self):
        state = SearchCheckpoint(self.music,"test","sig")
        state.save(self.track,1,"NOT_FOUND","ok",set(),False,[],[],[],[])
        record = json.loads(state.path.read_text(encoding="utf-8"))
        del record["status"]
        with state.path.open("a",encoding="utf-8") as output:
            output.write(json.dumps(record)+"\n")
        restored = SearchCheckpoint(self.music,"test","sig")
        self.assertEqual(restored.get(self.track,1)["status"],"NOT_FOUND")
        self.assertEqual(restored.invalid_lines,1)

    def test_checkpoint_returns_false_if_audio_has_vanished(self):
        state = SearchCheckpoint(self.music,"test","sig")
        self.track.unlink()
        self.assertFalse(state.save(self.track,1,"NOT_FOUND","",set(),False,[],[],[],[]))
        self.assertFalse(state.path.exists())

    def test_bad_provider_rows_do_not_reach_performance_or_csv_replay(self):
        state = SearchCheckpoint(self.music,"test","sig")
        state.save(self.track,1,"NOT_FOUND","ok",set(),False,[],[],[],[])
        record = json.loads(state.path.read_text(encoding="utf-8"))
        record["provider_rows"] = [["broken"]]
        state.path.write_text(json.dumps(record),encoding="utf-8")
        self.assertIsNone(SearchCheckpoint(self.music,"test","sig").get(self.track,1))

    def test_offline_only_move_during_match_leaves_no_orphan(self):
        db = fixture(self.root)
        def remove_track(*args):
            self.track.unlink()
            return finder.Hit(stages.TIMED,"test","test")
        with mock.patch.object(finder,"local_lrclib_search",side_effect=remove_track):
            self.profile(db)
        self.assertFalse(self.source.exists())

    def test_staged_profile_selects_explicit_database_first(self):
        cfg = self.default_db()
        db = fixture(self.music)
        with closing(sqlite3.connect(db)) as con, con:
            con.execute("UPDATE lyrics SET synced_lyrics=?", (GREEK,))
        with mock.patch.object(finder,"configure_lrclib_contact"), \
             mock.patch.object(finder,"show_provider_availability"):
            self.profile(db,"5")
        self.assertEqual(self.source.read_text(encoding="utf-8"), GREEK)
        self.assertNotEqual(cfg.read_text(encoding="utf-8"), str(db))

    def test_checkpoint_can_replay_display_path_distinct_from_canonical_path(self):
        state = SearchCheckpoint(self.music,"test","sig")
        # A report can use a relative, short or user-typed path. Its spelling
        # can differ from the resolved checkpoint key on Windows.
        provider = [self.track.name,1,"LRCLIB","NO_MATCH","",0.1,"",1]
        state.save(self.track,1,"NOT_FOUND","ok",set(),False,[],[],[provider],[])
        record = SearchCheckpoint(self.music,"test","sig").get(self.track,1)
        self.assertIsNotNone(record)
        self.assertEqual(record["provider_rows"],[provider])
