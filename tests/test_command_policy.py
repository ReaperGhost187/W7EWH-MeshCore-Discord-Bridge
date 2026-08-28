from __future__ import annotations

import unittest

from w7ewh_bridge.command_policy import (
    CommandRateLimiter,
    format_retry_wait,
    is_sender_allowlisted,
)


class AllowlistTests(unittest.TestCase):
    def test_empty_allowlist_denies_everyone(self) -> None:
        self.assertFalse(
            is_sender_allowlisted("111", {"222"}, set(), set())
        )

    def test_user_id_match_is_sufficient(self) -> None:
        self.assertTrue(
            is_sender_allowlisted("111", set(), {"111"}, {"999"})
        )

    def test_role_id_match_is_sufficient(self) -> None:
        self.assertTrue(
            is_sender_allowlisted("111", {"555"}, set(), {"555"})
        )

    def test_unknown_user_without_matching_role_is_denied(self) -> None:
        self.assertFalse(
            is_sender_allowlisted("111", {"200"}, {"999"}, {"555"})
        )


class RateLimiterTests(unittest.TestCase):
    def test_per_user_and_global_and_route_limits(self) -> None:
        clock = {"now": 100.0}

        def now() -> float:
            return clock["now"]

        limiter = CommandRateLimiter(
            user_seconds=5,
            route_seconds=3,
            global_seconds=2,
            clock=now,
        )

        self.assertEqual(limiter.acquire("user-a", "route-1"), 0.0)
        self.assertAlmostEqual(limiter.acquire("user-a", "route-2"), 5.0)
        self.assertAlmostEqual(limiter.acquire("user-b", "route-1"), 3.0)
        self.assertAlmostEqual(limiter.acquire("user-b", "route-2"), 2.0)

        clock["now"] = 106.0
        self.assertEqual(limiter.acquire("user-a", "route-1"), 0.0)

    def test_retry_wait_rounds_up_to_at_least_one_second(self) -> None:
        self.assertEqual(format_retry_wait(0.1), 1)
        self.assertEqual(format_retry_wait(2.1), 3)


if __name__ == "__main__":
    unittest.main()
