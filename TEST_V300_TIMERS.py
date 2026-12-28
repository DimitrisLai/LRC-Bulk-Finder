"""Timer cleanup regressions, with real Tcl timers and optional native windows."""
from __future__ import annotations
from contextlib import ExitStack
import os
import queue
import sys
import tempfile
import tkinter as tk
import unittest
from unittest import mock
from LRC_Control_Center import ControlCenter

POLL_NAMES={"_poll","_studio_tick","_v270_wave_poll","_v290_poll","_poll_v245"}


def timer_ids(root):
    return set(root.tk.splitlist(root.tk.call("after","info")))


def pump(root,ms):
    root.tk.eval(f"after {ms} {{set timer_test_done 1}}; vwait timer_test_done; update")


def controller(errors):
    """Admit Tcl timers on headless hosts. Do not initialize a Tk window."""
    app=ControlCenter.__new__(ControlCenter)
    tk.Tk.__init__(app,useTk=False)
    app.tk.createcommand("destroy",lambda name:None)
    app.tk.createcommand("bgerror",lambda message:errors.append(str(message)))
    app.winfo_exists=lambda:1
    app.messages=queue.Queue()
    app.stop_requested=app._stop_kill_attempted=False
    app._v290_progress=queue.Queue()
    app._v270_wave_queue=queue.Queue()
    app._v245_queue=queue.Queue()
    app.studio_player=mock.Mock()
    app.studio_player.position.return_value=0
    app.studio_position=mock.Mock()
    app._studio_duration=0
    app.studio_doc=None
    app.loop_a=None
    app.karaoke_window=None
    app.studio_tabs=mock.Mock()
    app.precision_tab=None
    return app


def arm(app):
    app._poll()
    app._studio_tick()
    app._v270_wave_poll()
    app._v290_poll()
    app._poll_v245()


class TimerLifecycle(unittest.TestCase):
    def setUp(self):
        self.errors=[]
        self.app=controller(self.errors)
        self.addCleanup(self.app.destroy)

    def test_twelve_closures_no_orphan_scripts(self):
        roots=[self.app]+[controller(self.errors) for _ in range(11)]
        for app in roots:
            arm(app)
            self.assertEqual(len(timer_ids(app)),5)
            app.destroy()
            self.assertFalse(timer_ids(app))
        pump(tk.Tcl(),260)
        self.assertEqual(self.errors,[])

    def test_rearmed_timers_are_cancelled(self):
        app=self.app
        arm(app)
        first=timer_ids(app)
        pump(app,215)
        current=timer_ids(app)
        self.assertEqual(len(current),5)
        self.assertTrue(current.isdisjoint(first))
        app.destroy()
        self.assertFalse(timer_ids(app))
        self.assertFalse(self.errors)

    def test_manual_polls_do_not_fork_more_timers(self):
        arm(self.app)
        first=timer_ids(self.app)
        for _ in range(6):
            arm(self.app)
        self.assertEqual(len(first),5)
        self.assertEqual(timer_ids(self.app),first)

    def test_destroy_does_not_cancel_unrelated_tcl_work(self):
        app=self.app
        arm(app)
        unrelated=app.tk.eval("after 0 {set unaffected 1}")
        app.destroy()
        self.assertEqual(timer_ids(app),{unrelated})
        app.tk.eval("update")
        self.assertEqual(app.tk.eval("set unaffected"),"1")
        self.assertFalse(self.errors)

    def test_no_rearming_during_close_and_player_closed_once(self):
        app=self.app
        app.studio_player.close.side_effect=lambda:app._schedule_ui_timer(1,app._poll)
        arm(app)
        app.destroy()
        app.destroy()
        app._schedule_ui_timer(1,app._poll)
        app.studio_player.close.assert_called_once_with()
        self.assertFalse(timer_ids(app))

    def test_superseded_countdown_only_runs_latest_callback(self):
        observed=[]
        def record(n):observed.append(n)
        self.app._schedule_ui_timer(0,record,1)
        self.app._schedule_ui_timer(0,record,2)
        self.assertEqual(len(timer_ids(self.app)),1)
        self.app.tk.eval("update")
        self.assertEqual(observed,[2])
        self.assertFalse(self.app._ui_timers)
        self.app._schedule_ui_timer(0,record,3)
        self.app.destroy()
        self.app.tk.eval("update")
        self.assertEqual(observed,[2])
        self.assertEqual(self.errors,[])

    def test_vetoed_close_keeps_timers_live(self):
        app=self.app
        arm(app)
        original=timer_ids(app)
        app._hardstop_pending=True
        app._dialog=mock.Mock()
        app._close()
        app._dialog.assert_called_once()
        self.assertFalse(app._ui_destroying)
        self.assertEqual(timer_ids(app),original)


@unittest.skipUnless(sys.platform=="win32" or os.environ.get("DISPLAY"),"Tk desktop required for window lifecycle")
class DesktopTimerTests(unittest.TestCase):
    def setUp(self):
        # TestCase.enterContext is unavailable on the supported Python 3.10.
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        folder = contexts.enter_context(tempfile.TemporaryDirectory())
        contexts.enter_context(mock.patch.dict(os.environ, APPDATA=folder, LOCALAPPDATA=folder))

    def test_native_close_and_reopen(self):
        for _ in range(3):
            app=ControlCenter()
            try:
                app.withdraw()
                app.update()
                self.assertEqual({fn.__name__ for fn in app._ui_timers},POLL_NAMES)
                ids=set(app._ui_timers.values())
                self.assertTrue(ids.issubset(timer_ids(app)))
            finally:
                app.destroy()
            self.assertTrue(ids.isdisjoint(timer_ids(app)))

    def test_native_rearmed_timers_removed_on_normal_close(self):
        app=ControlCenter()
        try:
            app.withdraw()
            first=set(app._ui_timers.values())
            pump(app,320)
            app._poll()
            app._poll()
            self.assertEqual({fn.__name__ for fn in app._ui_timers},POLL_NAMES)
            ids=set(app._ui_timers.values())
            self.assertTrue(ids.isdisjoint(first))
            self.assertTrue(ids.issubset(timer_ids(app)))
            with mock.patch.object(app,"_dialog",return_value=True):
                app._close()
            self.assertTrue(app._ui_destroying)
            self.assertTrue(ids.isdisjoint(timer_ids(app)))
        finally:
            app.destroy()


if __name__=="__main__":
    unittest.main(verbosity=2)
