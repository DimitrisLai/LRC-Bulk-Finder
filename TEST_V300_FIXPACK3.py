"""3.0.0 release regression tests. Only generated audio and simulated providers."""
import csv
import json
import os
from pathlib import Path
import tkinter as tk
from types import SimpleNamespace
import unittest
from unittest import mock

import LRC_Bulk_Finder as engine
from LRC_Control_Center import ControlCenter
from ui_locale import GuiLocale
import TEST_V300_FIXPACK1 as fixtures
from search_checkpoint import SearchCheckpoint
from search_profiles import save_profiles, PROVIDER_FAST, PROVIDER_FULL
import run_saved_profile
import review_candidates_gui as review
import v298_candidate_workbench as work
import candidate_review_v3 as compare
import lyric_sync_lab
import v245_features
import v250_manager as manager
import v260_studio as studio
import v270_precision as precision


class TestProFixes(unittest.TestCase):
    def setUp(self):
        fixtures.TestPack.setUp(self)
        self.first=engine.candidate_path(self.wav)
        self.second=engine.candidate_path(self.wav,2)
        self.public=self.wav.with_suffix('.lrc')

    def make_collision(self, number=1):
        path=engine.candidate_path(self.wav,number)
        return fixtures.make_audio(path.with_suffix('.wav'))

    def test_dashboard_counts_literal_remix_candidates_and_excludes_reserved_primaries(self):
        root = self.folder / "Αρχείο"
        root.mkdir()
        song = root / "Signal [Alpha Remix].wav"
        paths = [song, song.with_suffix(".candidate.wav"), song.with_suffix(".candidate.2.wav")]
        primary = [p.with_suffix(".lrc") for p in paths[1:]]
        alternatives = [song.with_suffix(f".candidate.{n}.lrc") for n in (3, 4)]
        for p in paths + primary + alternatives:
            p.write_bytes(p.name.encode())
        original = {p: p.read_bytes() for p in root.iterdir()}
        for _ in range(2):
            rows = v245_features.scan_library(root)
            self.assertEqual({r["name"]: (r["status"], r["candidates"]) for r in rows}, {
                song.name: ("Needs review", 2),
                paths[1].name: ("Has LRC", 0), paths[2].name: ("Has LRC", 0),
            })
        self.assertEqual({p: p.read_bytes() for p in root.iterdir()}, original)

    def test_p01_casefold_and_numbered_slots_across_formats(self):
        saved={}
        for i,ext in enumerate(sorted(engine.AUDIO_EXTENSIONS),1):
            name=engine.candidate_path(self.wav,i).with_suffix(ext).name.swapcase()
            other=self.folder/name
            other.write_bytes(b'protected')
            saved[other]=other.read_bytes()
        candidate=engine.CandidateReview()
        candidate.add('Tester','Signal','Test','review',fixtures.TEXT)
        result=engine.export_review_candidates(self.wav,1,candidate)
        self.assertEqual(Path(result[0][-1]),engine.candidate_path(self.wav,8))
        for p,b in saved.items():
            self.assertEqual(p.read_bytes(),b)
            self.assertFalse(p.with_suffix('.lrc').exists())

    def test_p01_reserved_primary_not_reused_for_same_text(self):
        self.make_collision()
        r=engine.CandidateReview()
        r.add('Tester','Signal','Test','review',fixtures.TEXT)
        self.first.write_bytes(r.items[0][-1].encode())
        rows=engine.export_review_candidates(self.wav,1,r)
        self.assertEqual(Path(rows[0][-1]),self.second)
        self.assertTrue(self.first.is_file())

    def test_p01_protected_primary_visible_as_blocked_no_preview_or_promotion(self):
        self.make_collision()
        self.first.write_bytes(fixtures.TEXT.encode())
        row,=review.list_review_candidates(self.folder)
        self.assertTrue(row['protected'] and row['ambiguous'])
        self.assertEqual(row['mp3'],self.first.with_suffix('.wav'))
        self.assertFalse(work.can_promote(row))
        self.assertEqual(work.primary_paths([row]),[])
        self.assertEqual(compare.group_candidates([row]),[])
        self.assertTrue(compare.read_snapshot(row).error)
        with self.assertRaises(ValueError):review.preview_candidate(self.first)
        counters,_=work.bulk_promote([self.first],self.folder,approved=True)
        self.assertEqual(counters,{'SKIPPED':1})
        self.assertEqual(self.first.read_bytes(),fixtures.TEXT.encode())
        self.assertFalse(self.public.exists())
        original=next(x for x in v245_features.scan_library(self.folder) if x['name']==self.wav.name)
        self.assertEqual(original['candidates'],0)

    def test_p01_recycle_rechecks_even_if_row_precedes_new_audio(self):
        self.second.write_bytes(b'protected')
        paths=work.selected_alternative_paths(review.list_review_candidates(self.folder))
        self.assertEqual(paths,[self.second])
        self.make_collision(2)
        self.assertEqual(work.selected_alternative_paths(review.list_review_candidates(self.folder)),[])
        recycle=mock.Mock()
        counts,_=work.bulk_recycle_alternatives(paths,self.folder,approved=True,recycler=recycle)
        self.assertEqual(counts,{'SKIPPED':1})
        recycle.assert_not_called()
        self.assertEqual(self.second.read_bytes(),b'protected')

    def test_p01_alternative_owned_by_another_track_cannot_be_shifted(self):
        self.make_collision(2)
        self.first.write_bytes(fixtures.TEXT.encode())
        self.second.write_bytes(b'protected')
        status,_=engine.promote_candidate_file(self.first)
        self.assertEqual(status,'PARTIAL')
        self.assertEqual(self.second.read_bytes(),b'protected')
        self.assertFalse(self.first.exists())
        self.assertTrue(self.public.is_file())

    def test_p01_no_shift_to_reserved_but_missing_primary(self):
        self.make_collision(2)
        self.first.write_bytes(fixtures.TEXT.encode())
        third=engine.candidate_path(self.wav,3)
        third.write_bytes(b'alternative')
        self.assertEqual(engine.promote_candidate_file(self.first)[0],'PARTIAL')
        self.assertFalse(self.second.exists())
        self.assertEqual(third.read_bytes(),b'alternative')

    def test_p01_undo_does_not_remove_newly_reserved_candidate(self):
        sid=manager.start_session(self.folder)
        self.second.write_bytes(b'protected')
        manager.record_created_file(self.second,session_id=sid)
        self.make_collision(2)
        result=manager.undo_session(sid,expected_root=self.folder)
        self.assertEqual(result['removed'],[])
        self.assertEqual(self.second.read_bytes(),b'protected')

    def test_p01_editors_skip_reserved_names(self):
        self.make_collision()
        self.make_collision(2)
        lines=[studio.LyricLine(.1,'one'),studio.LyricLine(.4,'two')]
        self.assertEqual(lyric_sync_lab.candidate_output_path(self.wav),engine.candidate_path(self.wav,3))
        self.assertEqual(studio.save_candidate(self.wav,lines),engine.candidate_path(self.wav,3))
        self.assertEqual(precision.export_candidate(self.wav,lines),engine.candidate_path(self.wav,4))
        self.public.write_bytes(fixtures.TEXT.encode())
        sample='[00:00.00] candidate\n'+fixtures.TEXT
        self.assertEqual(v245_features.save_shifted_candidate(self.wav,self.public,sample),
                         engine.candidate_path(self.wav,5))
        self.assertFalse(self.first.exists() or self.second.exists())
        self.second.write_bytes(fixtures.TEXT.encode())
        with self.assertRaises(ValueError):
            v245_features.save_shifted_candidate(self.wav,self.second,sample)

    def test_p02_fuzzy_named_remix_not_authoritative(self):
        for suffix in (' Remix',' Mix',' Remix (Radio Edit)',' Club Mix'):
            a,b='Long Synthetic Signal Alpha'+suffix,'Long Synthetic Signal Beta'+suffix
            self.assertFalse(engine.same_recording_version(a,b))
            self.assertTrue(engine.same_recording_version(a,a.upper()))
        self.assertTrue(engine.same_recording_version('Signal Alpha Remix','Signal [Alpha Remix]'))

    def test_p03_ignore_pre_fix_schema_preserve_original_journal(self):
        cp=SearchCheckpoint(self.folder,'test','old')
        self.assertTrue(cp.save(self.wav,1,'NOT_FOUND','',set(),False,[],[],[],[]))
        row=json.loads(cp.path.read_text())
        row['schema']=1
        del row['file_stamp']
        cp.path.write_text(json.dumps(row)+'\n')
        before=cp.path.read_bytes()
        self.assertIsNone(SearchCheckpoint(self.folder,'test','old').get(self.wav,1))
        self.assertEqual(cp.path.read_bytes(),before)
        self.assertTrue(cp.save(self.wav,1,'NOT_FOUND','',set(),False,[],[],[],[]))
        self.assertTrue(cp.path.read_bytes().startswith(before))
        self.assertEqual(SearchCheckpoint(self.folder,'test','old').get(self.wav,1)['status'],'NOT_FOUND')

    def test_p03_changed_after_preflight_cannot_be_checkpointed(self):
        stamp=engine._audio_stamp(self.wav)
        tmp=fixtures.make_audio(self.folder/'replacement.wav')
        os.utime(tmp,ns=(stamp[3],stamp[3]))
        os.replace(tmp,self.wav)
        cp=SearchCheckpoint(self.folder,'test','x')
        self.assertFalse(cp.save(self.wav,1,'NOT_FOUND','',set(),False,[],[],[],[],expected_stamp=stamp))
        self.assertFalse(cp.path.exists())

    def test_p04_invalid_rows_are_incomplete_valid_match_still_allowed(self):
        result={'trackName':'Signal','artistName':'Test','duration':1,'syncedLyrics':fixtures.TEXT}
        with mock.patch.object(engine,'LRCLIB_EXACT_FALLBACK',False):
            for bad in ({},None,'error',[None],[{}],[{'error':'busy'}],[dict(result,syncedLyrics=34)]):
                with self.subTest(bad=bad),mock.patch.object(engine,'direct_json',return_value=bad):
                    with self.assertRaises(engine.ProviderFailure):
                        engine.provider_lrclib('Signal','Test','',1,engine.CandidateReview())
            with mock.patch.object(engine,'direct_json',return_value=[{},result]):
                self.assertTrue(engine.provider_lrclib('Signal','Test','',1,engine.CandidateReview()).verified)
            with mock.patch.object(engine,'direct_json',return_value=[dict(result,syncedLyrics=None)]):
                self.assertIsNone(engine.provider_lrclib('Signal','Test','',1,engine.CandidateReview()))

    def test_p04_exact_schema_and_null(self):
        with mock.patch.object(engine,'LRCLIB_EXACT_FALLBACK',True):
            for data in ('null','{}','[]','{"error":"unavailable"}'):
                with self.subTest(data=data), mock.patch.object(engine,'direct_get',side_effect=['[]',data]):
                    with self.assertRaises(engine.ProviderFailure):
                        engine.provider_lrclib('Signal','Test','',1,engine.CandidateReview())
            with mock.patch.object(engine,'direct_get',side_effect=['[]',None]):
                self.assertIsNone(engine.provider_lrclib('Signal','Test','',1,engine.CandidateReview()))

    def test_p05_online_miss_key_does_not_hide_added_local_database(self):
        def key():return engine.search_history_key('LRCLIB','Signal','Test','',1)
        plain=key()
        db=self.root/'offline.sqlite3'
        db.write_bytes(b'test')
        with mock.patch.object(engine,'LOCAL_LRCLIB',SimpleNamespace(path=db)):
            self.assertNotEqual(key(),plain)
            first=key()
            db.write_bytes(b'changed database')
            self.assertNotEqual(key(),first)

    def run_scan(self,sources,*,full=False):
        eligible=PROVIDER_FULL if full else PROVIDER_FAST
        save_profiles({'Test':dict(folder=str(self.folder),action='1',greek=False,musicbrainz=False,
            local_ai=False,provider_mode='full' if full else 'fast',provider_pack='legacy',
            provider_exclusions=[p for p in eligible if p not in sources],
            history=False,recovery_wait=False,limit='a',exact_fallback=False,
            incremental=True,database='')},self.profiles)
        run_saved_profile.run_profile('Test',self.profiles)
        with (self.folder/'LRC_Finder_Report_v2_1_15.csv').open(encoding='utf-8-sig',newline='') as f:
            return list(csv.DictReader(f))

    def test_p06_unavailable_remains_partial_after_retry_and_restart(self):
        with mock.patch.object(engine,'OPTIONAL_TENCENT_AVAILABLE',False), \
             mock.patch.object(engine,'provider_synclrc',side_effect=[engine.ProviderFailure('Read timeout',timeout=True),None,None]) as sync, \
             mock.patch.object(engine,'provider_lrclib',return_value=None):
            rows=self.run_scan(['LRCLIB','SyncLRC','Tencent'],full=True)
            self.assertEqual([x['status'] for x in rows],['TIMEOUT','NOT_FOUND_PARTIAL'])
            self.assertIn('Tencent',rows[-1]['reason'])
            self.assertEqual(self.run_scan(['LRCLIB','SyncLRC','Tencent'],full=True)[-1]['status'],'NOT_FOUND_PARTIAL')
            self.assertEqual(sync.call_count,3)

    def test_p06_review_with_skipped_source_is_partial(self):
        def local(t,a,al,d,r):
            r.add('LRCLIB local',t,a,'review',fixtures.TEXT)
        with mock.patch.object(engine,'OPTIONAL_TENCENT_AVAILABLE',False), \
             mock.patch.object(engine,'provider_lrclib',side_effect=local):
            result=engine.search_song('Signal','Test','',1,engine.CandidateReview(),only_providers=['LRCLIB','Tencent'])
        self.assertEqual(result[1],'REVIEW_PARTIAL')
        self.assertIn('LRCLIB=REVIEW_AVAILABLE',result[3])
        stale=engine.search_history_key('Tencent','Signal','Test','',1)
        with mock.patch.multiple(engine,OPTIONAL_TENCENT_AVAILABLE=False,HISTORY_ENABLED=True,HISTORY_CACHE={stale:1}), \
             mock.patch.object(engine,'provider_lrclib',return_value=None):
            result=engine.search_song('Signal','Test','',1,engine.CandidateReview(),only_providers=['LRCLIB','Tencent'])
        self.assertEqual(result[1],'NOT_FOUND_PARTIAL')
        self.assertTrue(result[3][-1].startswith('Tencent=UNAVAILABLE'))

    def check_write_failure(self,exception,outcome):
        def save(path,hit):
            if isinstance(exception,FileExistsError):
                self.public.write_bytes(b'other writer')
            raise exception
        hit=engine.Hit(fixtures.TEXT,'LRCLIB','test',verified=True)
        with mock.patch.object(engine,'provider_lrclib',return_value=hit),mock.patch.object(engine,'save_hit',side_effect=save):
            rows=self.run_scan(['LRCLIB'])
        self.assertEqual(rows[0]['saved provider'],'')
        self.assertEqual(rows[0]['successful search variation'],'')
        self.assertEqual(rows[0]['provider outcomes'],'LRCLIB='+outcome)
        self.assertIn('Saved by provider: none',self.capture.getvalue())
        with next(self.folder.glob('LRC_Source_Statistics*.csv')).open(encoding='utf-8-sig',newline='') as f:
            self.assertTrue(all(int(row['saved'])==0 for row in csv.DictReader(f)))
        with next(self.folder.glob('LRC_Finder_Provider_Details*.csv')).open(encoding='utf-8-sig',newline='') as f:
            self.assertEqual(next(csv.DictReader(f))['outcome'],outcome)
        cp=json.loads(next(self.folder.glob('LRC_Run_Checkpoint*.jsonl')).read_text())
        self.assertEqual(cp['provider_rows'][0][3],outcome)
        scores=engine.ProviderPerformance(self.folder,('LRCLIB',))
        self.assertFalse(any(x['kind']=='SAVED' for x in scores.events.values()))

    def test_p07_competing_writer_is_not_our_install(self):
        self.check_write_failure(FileExistsError('appeared'),'EXISTS')
        self.assertEqual(self.public.read_bytes(),b'other writer')

    def test_p07_failed_write_is_not_a_saved_provider(self):
        self.check_write_failure(OSError('synthetic full volume'),'WRITE_FAILED')
        self.assertFalse(self.public.exists())

    def test_p08_real_tcl_status_variable_preserves_exit_code(self):
        interpreter=tk.Tcl()
        for language in ('en','el'):
            for code in (2,17,-1):
                proc=mock.Mock()
                c=SimpleNamespace(process=proc,active_folder=None,active_profile=None,
                    stop_requested=False,_hardstop_pending=False,_stop_verification_failed=False,
                    stop_button=mock.Mock(),_cleanup_stop_marker=mock.Mock(),
                    _refresh_review_background=mock.Mock(),_status_vars={},_locale_is_refreshing=False,
                    gui_locale=GuiLocale(language))
                for name in ('phase','progress_text','sync_status','preset_description','benchmark_status'):
                    setattr(c,name,tk.StringVar(master=interpreter))
                c._tr=lambda text:ControlCenter._tr(c,text)
                c._status_changed=lambda v:ControlCenter._status_changed(c,v)
                ControlCenter._init_language_status_tracking(c)
                ControlCenter._finish_search_worker(c,proc,code)
                self.assertIsNone(c.process)
                self.assertIn(str(code),c.phase.get())
                self.assertIn('Η αναζήτηση διακόπηκε' if language=='el' else 'Worker stopped unexpectedly',c.phase.get())


if __name__=='__main__':
    unittest.main(verbosity=2)
