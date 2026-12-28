"""Test 3. Offline network faults, cache recovery and folder summaries.

These tests generate their own tiny files. All service calls are simulated.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import io
import json
import time
import types
import unittest
from unittest import mock

import requests
from urllib3.exceptions import ReadTimeoutError
import LRC_Bulk_Finder as engine
import TEST_V300_FIXPACK1 as fixtures
import run_saved_profile as worker
from search_checkpoint import SearchCheckpoint
from search_profiles import save_profiles
from stage_counters import StageCounters
from ui_locale import GuiLocale

EMPTY={"code":200,"result":{"songCount":0}}
SAMPLE=fixtures.TEXT
META="https://music.163.com/api/search/pc"
LYRIC="https://music.163.com/api/song/lyric"


def response(data=EMPTY,status=200,headers=None):
    item=requests.Response()
    item.status_code=status
    item.headers.update(headers or {})
    item._content=data if isinstance(data,bytes) else json.dumps(data).encode()
    item._content_consumed=True
    return item


class Client:
    """Small adapter test double. A separate probe runs the real dependency."""
    def __init__(self):
        self.session=requests.Session()

    def get_lrc(self,query):
        data=self.session.get(META+"?ignored=private",params={"s":query}).json()
        if not data.get("result",{}).get("songs"):return None
        result=self.session.get(LYRIC).json()
        return types.SimpleNamespace(synced=result.get("lrc",{}).get("lyric"),unsynced=None)


class RegressionTests(unittest.TestCase):
    def setUp(self):
        fixtures.TestPack.setUp(self)
        stack=contextlib.ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(mock.patch.multiple(engine,
            HISTORY_CACHE={},HISTORY_PATH=self.root/"history.jsonl",HISTORY_ENABLED=True,
            MB_DISABLED_REASON=None,MB_RETRY_AT=0.0,MB_FAILURE_STREAK=0,MB_DEFERRED=set(),
            MB_DISK_CACHE=None,MB_CACHE={},MB_CACHE_DURATIONS={},MB_CALLS=0,
            GREEK_WORDS={},GREEK_TITLE_ALIASES={},GREEK_ARTIST_ALIASES={},
            G2G_SONG_PLANS={},ROUND=1,ACTIVE_HTTP_TRACE=None,
            syncedlyrics=types.SimpleNamespace(NetEase=Client,Musixmatch=Client,Megalobiz=Client)))
        stack.enter_context(mock.patch.object(engine,"wait_for"))
        stack.enter_context(mock.patch.object(engine,"provider_lrclib",return_value=None))
        self.get=stack.enter_context(mock.patch.object(requests.Session,"get",
                                      side_effect=AssertionError("unexpected service call")))

    def lookup(self,*answers,source="NetEase",title="Signal"):
        self.get.side_effect=answers
        self.retry=set()
        self.traces=[]
        self.review=engine.CandidateReview()
        hit,status,detail,self.calls=engine.search_song(title,"Tester","",1,self.review,
            only_providers=[source],retry_targets=self.retry,request_traces=self.traces)
        self.assertIsNone(hit)
        return status

    def profile(self,sources=("LRCLIB","NetEase"),limit="a",**options):
        config=dict(folder=str(self.folder),action="1",greek=False,musicbrainz=False,
            local_ai=False,provider_mode="fast",provider_pack="legacy",
            provider_exclusions=[p for p in engine.FAST_PROVIDERS if p not in sources],
            history=True,recursive=True,incremental=True,recovery_wait=False,limit=limit,
            exact_fallback=False,database="")
        config.update(options)
        save_profiles({"Test":config},self.profiles)

    def scan(self):
        with contextlib.redirect_stdout(io.StringIO()) as buffer:
            worker.run_profile("Test",self.profiles)
        return buffer.getvalue()

    def reports(self):
        with (self.folder/"LRC_Finder_Report_v2_1_15.csv").open(encoding="utf-8-sig",newline="") as stream:
            return list(csv.DictReader(stream))

    def test_read_timeout_retries_only_netease_and_redacts_details(self):
        self.assertEqual(self.lookup(requests.ReadTimeout("private access data")),"TIMEOUT")
        self.assertEqual(self.retry,{"NetEase"})
        self.assertNotIn("private",repr((self.traces,self.calls)))
        self.assertEqual(self.traces[0][0]["status"],"NETWORK_TIMEOUT")
        self.assertFalse(engine.HISTORY_PATH.exists())

    def test_wrapped_read_timeout_is_retryable(self):
        exc=requests.ConnectionError(ReadTimeoutError(None,"/path","test"))
        self.assertEqual(self.lookup(exc),"TIMEOUT")
        self.assertEqual(self.retry,{"NetEase"})

    def test_disconnect_not_negative_or_timeout(self):
        self.assertEqual(self.lookup(requests.ConnectionError("reset")),"SERVER_ERROR")
        self.assertEqual(self.retry,set())
        self.assertEqual(self.traces[0][0]["status"],"NETWORK_ERROR")
        self.assertFalse(engine.HISTORY_CACHE)
        self.assertEqual(self.lookup(response()),"NOT_FOUND")
        self.assertEqual(self.get.call_count,2)

    def test_clean_empty_response_cached_and_no_new_request(self):
        self.assertEqual(self.lookup(response()),"NOT_FOUND")
        self.assertIn("NetEase=NO_MATCH",self.calls)
        engine.load_search_history(engine.HISTORY_PATH)
        self.assertEqual(self.lookup(),"NOT_FOUND")
        self.assertEqual(self.calls,["NetEase=CACHED_NO_MATCH"])
        self.assertEqual(self.get.call_count,1)

    def test_old_ambiguous_misses_invalidated_only_for_affected_sources(self):
        for source in ("LRCLIB","SyncLRC","NetEase","Megalobiz","Musixmatch"):
            data=[engine.VERSION,source,"Signal","Tester","",1.0,[("Signal","Tester")]]
            old=hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            current=engine.search_history_key(source,"Signal","Tester","",1)
            # Test 3.3 invalidates malformed-response misses for LRCLIB too.
            self.assertEqual(old==current,source=="SyncLRC")
            if source=="NetEase":engine.store_completed_no_match(old)
        self.assertEqual(self.lookup(response()),"NOT_FOUND")
        self.get.assert_called_once()

    def test_invalid_payload_service_errors_and_http_errors_are_not_misses(self):
        for item in (response(b"bad"),response({}),response({"code":200,"result":{}}),
                     response({"code":200,"result":{"songCount":3}}),
                     response({"code":503}),response(status=503),response(status=500)):
            with self.subTest(data=item.status_code):
                engine.PROVIDER_RECOVERY_AT.clear()
                self.assertEqual(self.lookup(item),"SERVER_ERROR")
                self.assertEqual(self.retry,set())
                self.assertIn("NetEase=ERROR",self.calls[0])
                self.assertFalse(engine.HISTORY_CACHE)

    def test_rate_limit_retains_wait_and_forbids_retry(self):
        for item in (response(status=429,headers={"Retry-After":"120"}),
                     response({"code":429},headers={"Retry-After":"120"})):
            engine.blocked.clear()
            engine.COOLDOWN_UNTIL.clear()
            now=time.time()
            self.assertEqual(self.lookup(item),"DEFERRED_RATE_LIMIT")
            self.assertIn("NetEase",engine.blocked)
            self.assertGreaterEqual(engine.COOLDOWN_UNTIL["NetEase"],now+119)
            self.assertFalse(self.retry)
            self.assertFalse(engine.HISTORY_CACHE)

    def test_access_denied_blocks_only_affected_source(self):
        self.lookup(response(status=403))
        self.assertEqual(set(engine.blocked),{"NetEase"})
        self.assertFalse(self.retry)
        self.assertFalse(engine.HISTORY_CACHE)

    def test_lyrics_request_timeout_after_successful_search(self):
        found=response({"code":200,"result":{"songs":[{"id":123}]}})
        self.assertEqual(self.lookup(found,requests.ReadTimeout()),"TIMEOUT")
        self.assertEqual([x["status"] for x in self.traces[0]],["200","NETWORK_TIMEOUT"])
        self.assertFalse(engine.HISTORY_CACHE)

    def test_candidate_remains_review_only_when_later_variant_fails(self):
        found=response({"code":200,"result":{"songs":[{"id":123}]}})
        body=response({"code":200,"lrc":{"lyric":SAMPLE}})
        with mock.patch.object(engine,"query_variants",return_value=[("Signal","Tester"),("Άλλο","Tester")]):
            status=self.lookup(found,body,requests.ConnectionError())
        self.assertEqual(status,"REVIEW_PARTIAL")
        self.assertEqual(self.review.count["NetEase"],1)
        self.assertFalse(engine.HISTORY_CACHE)
        self.assertFalse(self.wav.with_suffix(".lrc").exists())

    def test_other_library_sources_propagate_failures(self):
        for provider in ("Megalobiz","Musixmatch"):
            self.assertEqual(self.lookup(requests.ConnectionError(),source=provider),"SERVER_ERROR")
            self.assertFalse(engine.HISTORY_CACHE)
        self.assertEqual(self.lookup(response({"message":{"header":{"status_code":401}}}),
                                     source="Musixmatch"),"SERVER_ERROR")
        self.assertIn("Musixmatch",engine.blocked)

    def test_real_profile_retries_timeout_only_then_reuses_completed_chain(self):
        self.profile()
        self.get.side_effect=[requests.ReadTimeout(),response()]
        log=self.scan()
        self.assertIn("Retry ONLY: NetEase",log)
        self.assertEqual(self.get.call_count,2)
        engine.provider_lrclib.assert_called_once()
        self.assertEqual([r["status"] for r in self.reports()],["TIMEOUT","NOT_FOUND"])
        again=self.scan()
        self.assertEqual(self.get.call_count,2)
        self.assertEqual(again.count("(no repeat requests)"),2)
        self.assertNotIn("{checkpoint.path}",again)
        self.assertIn("File: "+str(next(self.folder.glob("LRC_Run_Checkpoint*.jsonl"))),again)

    def test_connection_error_classified_as_partial_next_run_recovers(self):
        self.profile()
        self.get.side_effect=[requests.ConnectionError(),response()]
        log=self.scan()
        self.assertIn("NOT FOUND (completed searches): 0",log)
        self.assertEqual(self.reports()[0]["status"],"NOT_FOUND_PARTIAL")
        self.assertIn(self.wav.name,(self.folder/"LRC_Timeouts.txt").read_text("utf-8-sig"))
        self.assertNotIn(self.wav.name,(self.folder/"LRC_Not_Found.txt").read_text("utf-8-sig"))
        self.scan()
        self.assertEqual(self.get.call_count,2)
        self.assertEqual(self.reports()[0]["status"],"NOT_FOUND")
        self.assertIn("LRCLIB=CACHED_NO_MATCH",self.reports()[0]["provider outcomes"])

    def test_unrelated_failed_provider_is_not_erased_by_successful_retry(self):
        self.profile()
        engine.provider_lrclib.side_effect=engine.ProviderFailure("connection lost")
        self.get.side_effect=[requests.ReadTimeout(),response()]
        self.scan()
        self.assertEqual(self.reports()[-1]["status"],"NOT_FOUND_PARTIAL")
        self.assertIn("incomplete sources: LRCLIB",self.reports()[-1]["reason"])

    def test_stale_terminal_retry_cannot_close_a_fresh_timeout(self):
        def write(cp,stage,status):
            self.assertTrue(cp.save(self.wav,stage,status,"",{"NetEase"} if status=="TIMEOUT" else set(),
                                    False,[],[],[],[]))
        cp=SearchCheckpoint(self.folder,"test","same")
        write(cp,1,"TIMEOUT")
        write(cp,2,"NOT_FOUND")
        new=SearchCheckpoint(self.folder,"test","same")
        self.assertEqual(new.get(self.wav,1)["status"],"TIMEOUT")
        write(new,1,"TIMEOUT")
        self.assertIsNone(new.get(self.wav,1))
        write(new,2,"TIMEOUT")
        write(new,3,"TIMEOUT")
        self.assertIsNone(new.get(self.wav,1))
        self.assertIsNone(new.get(self.wav,3))

    def test_optional_timeout_then_nonblocking_musicbrainz_recovery(self):
        engine.MB_ENABLED=True
        failure=engine.ProviderFailure("SSL handshake timed out",timeout=True)
        with mock.patch.object(engine,"direct_json",side_effect=[failure,{"recordings":[]}]) as metadata:
            engine.musicbrainz_variant("First","Tester",1)
            self.assertIsNone(engine.MB_DISABLED_REASON)
            self.assertGreater(engine.MB_RETRY_AT,time.monotonic())
            engine.musicbrainz_variant("Second","Tester",1)
            metadata.assert_called_once()
            engine.MB_RETRY_AT=time.monotonic()-1
            engine.musicbrainz_variant("Third","Tester",1)
            self.assertEqual(metadata.call_count,2)
            self.assertEqual(engine.MB_FAILURE_STREAK,0)
            self.assertEqual(len(engine.MB_DEFERRED),2)

    def test_musicbrainz_deferred_can_retry_next_scan_without_repeating_clean_miss(self):
        self.profile(("LRCLIB",),musicbrainz=True)
        with mock.patch.object(engine,"direct_json",side_effect=[
                engine.ProviderFailure("timed out",timeout=True),{"recordings":[]}]) as metadata:
            log=self.scan()
            self.assertIn("MusicBrainz metadata unavailable or deferred",log)
            self.scan()
            self.assertEqual(metadata.call_count,2)
            engine.provider_lrclib.assert_called_once()

    def test_musicbrainz_hard_stall_and_429_do_not_probe_again(self):
        for failure in (engine.ProviderFailure("hard stall",stall=True),
                        engine.ProviderFailure("HTTP 429",rate_limit=True)):
            with mock.patch.multiple(engine,MB_DISABLED_REASON=None,MB_FAILURE_STREAK=0,MB_CACHE={}), \
                 mock.patch.object(engine,"direct_json",side_effect=failure) as metadata:
                engine.MB_ENABLED=True
                engine.musicbrainz_variant("First","Tester",1)
                engine.musicbrainz_variant("Second","Tester",1)
                metadata.assert_called_once()

    def test_folder_134_including_existing_live_candidates_and_subfolders(self):
        self.profile(("LRCLIB",))
        self.wav.unlink()
        (self.folder/"Άλμπουμ").mkdir()
        for i in range(134):
            root=self.folder if i<100 else self.folder/"Άλμπουμ"
            song=root/("Artist - %03d%s.wav"%(i," (LIVE)" if i>=132 else ""))
            fixtures.make_audio(song)
            if i<81:song.with_suffix(".lrc").write_bytes(b"keep")
        def result(title,artist,album,duration,review):
            if int(title)<88:return engine.Hit(SAMPLE,"LRCLIB","verified","ORIGINAL",True)
            if int(title)<94:review.add("LRCLIB",title,artist,"review",SAMPLE)
        engine.provider_lrclib.side_effect=result
        with mock.patch.object(engine,"song_info",side_effect=lambda p:(p.stem[-3:],"Tester","",1)) as metadata:
            log=self.scan()
        self.assertEqual(metadata.call_count,51)
        self.assertEqual(engine.provider_lrclib.call_count,51)
        self.assertIn("Folder LRC coverage: 88/134 (65.7%) | Existing: 81 | New: 7",log)
        self.assertIn("REVIEW REQUIRED: 6",log)
        self.assertIn("NOT FOUND (completed searches): 38",log)
        self.assertIn("LIVE tracks skipped (not searched): 2",log)
        self.assertEqual(len(list(self.folder.rglob("*.candidate.lrc"))),6)
        self.assertEqual(sum(f.read_bytes()==b"keep" for f in self.folder.rglob("*.lrc")),81)

    def test_empty_and_fully_covered_folder_no_requests(self):
        self.profile(("LRCLIB",))
        self.wav.with_suffix(".lrc").write_bytes(b"")
        self.assertIn("Folder LRC coverage: 1/1 (100.0%)",self.scan())
        self.wav.unlink()
        self.assertIn("Folder LRC coverage: 0/0 (N/A)",self.scan())
        engine.provider_lrclib.assert_not_called()

    def test_limit_live_overlap_candidate_only_and_collision(self):
        self.profile(("LRCLIB",),limit="1")
        live=fixtures.make_audio(self.folder/"Track (LIVE).wav")
        live.with_suffix(".lrc").write_text("EXISTING")
        self.wav.with_suffix(".candidate.lrc").write_text("candidate")
        fixtures.make_audio(self.folder/"Test - Another.wav")
        for suffix in (".mp3",".flac"):(self.folder/("collision"+suffix)).write_bytes(b"x")
        (self.folder/"collision.lrc").write_bytes(b"ambiguous")
        log=self.scan()
        self.assertIn("Folder LRC coverage: 1/3 (33.3%)",log)
        self.assertIn("Ambiguous audio paths excluded from coverage: 2",log)
        engine.provider_lrclib.assert_called_once()

    def test_offline_summary_and_candidate_not_counted(self):
        from TEST_OFFLINE_FOLDER_V2_1_15 import fixture
        db=fixture(self.root)
        self.profile(("LRCLIB",),action="4",database=str(db))
        existing=fixtures.make_audio(self.folder/"A - Existing.wav")
        existing.with_suffix(".lrc").write_bytes(b"keep")
        self.wav.with_suffix(".candidate.lrc").write_text("review only")
        self.assertIn("Folder LRC coverage: 1/2 (50.0%)",self.scan())
        engine.provider_lrclib.assert_not_called()
        self.get.assert_not_called()

    def test_partial_is_not_counted_as_no_match_and_ui_is_bilingual(self):
        counter=StageCounters()
        counter.start(1)
        counter.add(self.wav,"NOT_FOUND_PARTIAL")
        self.assertEqual(counter.values()["not_found"],0)
        text="Folder LRC coverage: 88/134 (65.7%) | Existing: 81 | New: 7"
        self.assertEqual(GuiLocale("en").tr(text),text)
        self.assertEqual(GuiLocale("el").tr(text),"Κάλυψη LRC φακέλου: 88/134 (65.7%) | Υπάρχοντα: 81 | Νέα: 7")

    def test_greek_dictionary_preserves_original_and_ignores_unknown(self):
        engine.GREEK_MODE=True
        engine.load_greek_words()
        self.assertEqual(engine.dictionary_greek_title("O Mavros Gatos"),"Ο μαύρος γάτος")
        self.assertIsNone(engine.dictionary_greek_title("Unknownzz Gatos"))
        engine.precompute_greek_plan("Me Stelnis","Tester",None)
        variants=engine.query_variants("Me Stelnis","Tester")
        self.assertEqual(variants[0],("Me Stelnis","Tester"))
        self.assertIn(("Με στέλνεις","Tester"),variants)


if __name__=="__main__":
    unittest.main(verbosity=2)
