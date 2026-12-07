"""The native render runs under the UI guard: a modal error dialog fails the render with its text."""

from contextlib import contextmanager
import threading
from unittest import TestCase

from tableau_api_bridge import TableauSession


class FakeUi:
    def __init__(self, events):
        self.events = events
        self.guard = None

    @contextmanager
    def operation(self, guard=False, **_):
        self.guard = guard
        report = {}
        yield report
        report["events"] = self.events


def session_with(events):
    session = object.__new__(TableauSession)
    session.exclusive = threading.RLock()
    session.ui_busy = threading.Lock()
    session.pane_fix = None
    session.ui = FakeUi(events)
    session.desktop_ui = lambda: session.ui
    return session


DIALOG = {"kind": "dialog-closed", "window": {"messageText": "<b>The sheet is unavailable</b>"}}


class RenderGuardTest(TestCase):
    def test_a_render_without_dialog_returns_its_response_under_the_guard(self):
        session = session_with([])
        self.assertEqual(session.rendered(lambda: (200, {}, b"{}")), (200, {}, b"{}"))
        self.assertTrue(session.ui.guard)

    def test_a_dialog_closed_during_the_render_fails_it_with_the_dialog_text(self):
        session = session_with([DIALOG])
        with self.assertRaisesRegex(RuntimeError, "Tableau showed a dialog: The sheet is unavailable"):
            session.rendered(lambda: (500, {}, b"{}"))

    def test_the_dialog_text_wins_over_the_error_the_blocked_export_raised(self):
        session = session_with([DIALOG])

        def render():
            raise OSError("timed out")
        with self.assertRaisesRegex(RuntimeError, "The sheet is unavailable"):
            session.rendered(render)

    def test_an_export_error_without_dialog_is_raised_unchanged(self):
        session = session_with([])

        def render():
            raise ValueError("Tableau did not write the image")
        with self.assertRaisesRegex(ValueError, "did not write"):
            session.rendered(render)
        self.assertFalse(session.ui_busy.locked())
