# -*- coding: utf-8 -*-
"""Tests for bounded AlphaSift US market close context."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import pandas as pd

from peakzig.core.services import alphasift_us_market


class AlphaSiftUsMarketContextTestCase(unittest.TestCase):
    def setUp(self) -> None:
        alphasift_us_market.clear_dsa_us_market_close_cache()

    def tearDown(self) -> None:
        alphasift_us_market.clear_dsa_us_market_close_cache()

    def test_context_passes_short_timeout_to_yfinance_download(self) -> None:
        history = pd.DataFrame(
            {"Close": [100.0, 102.0]},
            index=pd.to_datetime(["2026-07-06", "2026-07-07"]),
        )

        with (
            patch.dict(
                os.environ,
                {
                    "DSA_US_MARKET_CLOSE_SYMBOLS": "SPX:标普500",
                    "DSA_US_MARKET_CLOSE_TIMEOUT_SECONDS": "3",
                },
                clear=False,
            ),
            patch("peakzig.core.services.alphasift_us_market._download_yfinance_history", return_value=history) as download_mock,
        ):
            payload = alphasift_us_market.get_dsa_us_market_close_context(force_refresh=True)

        self.assertEqual(payload["status"], "partial")
        self.assertEqual(payload["indices"][0]["symbol"], "SPX")
        self.assertEqual(payload["indices"][0]["change_pct"], 2.0)
        timeout_seconds = download_mock.call_args.kwargs["timeout_seconds"]
        self.assertGreater(timeout_seconds, 0)
        self.assertLessEqual(timeout_seconds, 3)

    def test_context_uses_stale_cache_when_refresh_fails(self) -> None:
        history = pd.DataFrame(
            {"Close": [100.0, 101.0]},
            index=pd.to_datetime(["2026-07-06", "2026-07-07"]),
        )

        with (
            patch.dict(
                os.environ,
                {
                    "DSA_US_MARKET_CLOSE_SYMBOLS": "SPX:标普500",
                    "DSA_US_MARKET_CLOSE_TIMEOUT_SECONDS": "3",
                },
                clear=False,
            ),
            patch("peakzig.core.services.alphasift_us_market._download_yfinance_history", return_value=history),
        ):
            first_payload = alphasift_us_market.get_dsa_us_market_close_context(force_refresh=True)

        with (
            patch.dict(
                os.environ,
                {
                    "DSA_US_MARKET_CLOSE_SYMBOLS": "SPX:标普500",
                    "DSA_US_MARKET_CLOSE_TIMEOUT_SECONDS": "3",
                },
                clear=False,
            ),
            patch("peakzig.core.services.alphasift_us_market._download_yfinance_history", side_effect=TimeoutError("download timeout")),
        ):
            second_payload = alphasift_us_market.get_dsa_us_market_close_context(force_refresh=True)

        self.assertEqual(first_payload["summary"], second_payload["summary"])
        self.assertTrue(second_payload["stale"])
        self.assertIn("download timeout", " ".join(second_payload["warnings"]))


if __name__ == "__main__":
    unittest.main()
