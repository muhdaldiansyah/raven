import unittest
import time
from datetime import datetime, timezone
from internet_lab.search import *

class SearchTests(unittest.TestCase):
    def test_two_attempts_and_immutable_query(self):
        b = Budget()
        seen = []
        def provider(plan, deadline):
            seen.append(plan)
            return Result("no_results")
        req = Request("2008 financial crisis", "news", "any")
        result, attempts = execute(req, provider, b, authorize=lambda q: True,
            deadline=time.monotonic()+5, fallback_mode="web")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(b.remaining, 2)
        self.assertTrue(all(x.request == req for x in seen))
        self.assertEqual(result.status, "no_results")

    def test_rate_limit_stops(self):
        b = Budget()
        _, attempts = execute(Request("public"), lambda *_: Result("rate_limited"), b,
            authorize=lambda q: True, deadline=time.monotonic()+5, fallback_mode="news")
        self.assertEqual(len(attempts), 1)

    def test_privacy_and_exhaustion(self):
        def no_call(*args): self.fail("provider called")
        for budget, allow in [(Budget(0), True), (Budget(), False)]:
            _, attempts = execute(Request("public"), no_call, budget,
                authorize=lambda q: allow, deadline=time.monotonic()+5)
            self.assertFalse(attempts)

    def test_today_not_rolling_day(self):
        now = datetime(2026,12,8,1,0,tzinfo=timezone.utc)
        today, _ = window("today", now, "Asia/Kuala_Lumpur")
        day, _ = window("day", now, "Asia/Kuala_Lumpur")
        self.assertEqual(today.hour, 16)
        self.assertNotEqual(day, today)

    def test_provider_date_retained(self):
        result = normalize([dict(url="https://example.com/x", title="x", body="fact", date="2026-12-08")])
        self.assertEqual(result[0].provider_date, "2026-12-08")
