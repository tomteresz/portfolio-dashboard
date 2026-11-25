"""Regression checks for persistent, comparable market breadth readings."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from portfolio_app.breadth_history import capture_breadth_history, load_breadth_history


class BreadthHistoryTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parents[1] / ".tmp"
        scratch.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=scratch, suffix=".sqlite3", delete=False) as file:
            self.path = Path(file.name)
        self.path.unlink()
        self.addCleanup(self.path.unlink, missing_ok=True)
        self.close = datetime(2026, 11, 27, 18, tzinfo=timezone.utc)
        self.session = {"start": (self.close - timedelta(hours=3, minutes=30)).timestamp(),
                        "end": self.close.timestamp()}

    def sample(self, minutes_after_close, up, down, *, now=None, session=None):
        fetched = self.close + timedelta(minutes=minutes_after_close)
        return load_breadth_history({"fetched_at": fetched, "advancing": up, "declining": down},
                                    self.session if session is None else session,
                                    now=now or fetched, path=self.path)

    def test_only_latest_post_close_sample_is_saved_on_short_session(self):
        self.assertEqual(self.sample(-1, 3000, 2000), [])
        self.assertEqual(self.sample(14, 3000, 2000, now=self.close + timedelta(minutes=16)), [])
        self.assertEqual(self.sample(24 * 60, 3000, 2000), [])
        self.assertEqual(self.sample(20, 3000, 2000, session={}), [])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.sample(15, 3000, 2000)[0]["net"], 1000)
        expected = [{"day": "2026-11-27", "advancing": 2300, "declining": 2700, "net": -400}]
        self.assertEqual(self.sample(20, 2300, 2700), expected)
        self.assertEqual(self.sample(16, 3000, 2000, now=self.close + timedelta(minutes=21)), expected)

    def test_saved_sample_is_available_offline_for_fourteen_calendar_days(self):
        sample = self.sample(15, 2500, 2500)
        self.assertEqual(sample[0]["net"], 0)
        last_visible = self.close + timedelta(days=13)
        self.assertEqual(load_breadth_history(None, None, now=last_visible, path=self.path), sample)
        self.assertEqual(load_breadth_history(None, None, now=last_visible + timedelta(days=1), path=self.path), [])

    def test_collector_saves_after_short_session_without_portfolio_quotes(self):
        eligible = self.close + timedelta(minutes=15)
        reading = {"fetched_at": eligible, "advancing": 2500, "declining": 2700}
        with patch("portfolio_app.breadth_history.fetch_breadth", return_value=reading) as fetch:
            capture_breadth_history(now=eligible - timedelta(days=1), path=self.path)
            capture_breadth_history(now=eligible - timedelta(minutes=1), path=self.path)
            fetch.assert_not_called()
            capture_breadth_history(now=eligible, path=self.path)
            capture_breadth_history(now=eligible + timedelta(minutes=1), path=self.path)
            capture_breadth_history(now=eligible + timedelta(days=1), path=self.path)
        fetch.assert_called_once_with()
        self.assertEqual(load_breadth_history(now=eligible, path=self.path),
                         [{"day": "2026-11-27", "advancing": 2500, "declining": 2700, "net": -200}])

    def test_collector_uses_regular_close_under_23_hour_schedule(self):
        eligible = datetime(2026, 12, 7, 21, 15, tzinfo=timezone.utc)
        overnight = datetime(2026, 12, 8, 2, tzinfo=timezone.utc)
        reading = {"fetched_at": eligible, "advancing": 2400, "declining": 2800}
        with patch("portfolio_app.breadth_history.fetch_breadth", return_value=reading) as fetch:
            capture_breadth_history(now=overnight, path=self.path)
            fetch.assert_not_called()
            capture_breadth_history(now=eligible, path=self.path)
        self.assertEqual(load_breadth_history(now=eligible, path=self.path)[0]["day"], "2026-12-07")
