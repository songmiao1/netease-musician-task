from __future__ import annotations

import unittest
from datetime import datetime

from app.action_runner import decide_auto_interval, normalize_cookie, parse_tasks
from app.browser.helpers import cookie_header_to_playwright


class ActionRunnerTests(unittest.TestCase):
    def test_normalize_raw_music_u(self):
        self.assertEqual(normalize_cookie("", "token-value"), "MUSIC_U=token-value")

    def test_normalize_cookie_header_prefix(self):
        self.assertEqual(normalize_cookie("Cookie: MUSIC_U=abc", ""), "MUSIC_U=abc")

    def test_parse_cookie_header_keeps_equals_in_value(self):
        cookies = cookie_header_to_playwright("MUSIC_U=abc==; __csrf=def")
        self.assertEqual(cookies[0]["value"], "abc==")
        self.assertEqual([cookie["name"] for cookie in cookies], ["MUSIC_U", "__csrf"])

    def test_parse_tasks_rejects_unknown_task(self):
        with self.assertRaises(ValueError):
            parse_tasks("checkin,unknown")

    def test_auto_interval_publishes_on_first_run(self):
        kind, _reason = decide_auto_interval(
            {},
            datetime(2026, 7, 18, 9, 30),
            interval_days=3,
            max_monthly_sends=4,
        )
        self.assertEqual(kind, "publish")

    def test_auto_interval_respects_publish_gap(self):
        kind, _reason = decide_auto_interval(
            {"month_tag": "2026-07", "monthly_sends": 1, "last_publish_date": "2026-07-17"},
            datetime(2026, 7, 18, 9, 30),
            interval_days=3,
            max_monthly_sends=4,
        )
        self.assertIsNone(kind)

    def test_auto_interval_prioritizes_due_vip(self):
        kind, _reason = decide_auto_interval(
            {"further_vip_get_time": 1},
            datetime(2026, 7, 18, 9, 30),
            interval_days=3,
            max_monthly_sends=4,
        )
        self.assertEqual(kind, "vip")


if __name__ == "__main__":
    unittest.main()
