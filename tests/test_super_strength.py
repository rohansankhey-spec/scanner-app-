import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

import scanner


class LaguerreMovingAverageTests(unittest.TestCase):
    def test_constant_series_stays_constant(self):
        result = scanner.laguerre_moving_average(np.full(8, 42.0), gamma=0.75)

        np.testing.assert_allclose(result, 42.0)

    def test_rejects_invalid_gamma(self):
        with self.assertRaises(ValueError):
            scanner.laguerre_moving_average(np.array([1.0, 2.0]), gamma=1.0)


class SuperStrengthSignalTests(unittest.TestCase):
    def run_two_of_three_buy_setup(self, closes):
        dates = pd.date_range("2026-01-01", periods=len(closes)).strftime("%Y-%m-%d")
        history = pd.DataFrame({
            "date": dates,
            "ex": "NSE",
            "id": "AAA",
            "sym": "AAA",
            "isin": "INE000AAA000",
            "close": closes,
            "vol": 1000.0,
        })
        values = np.ones(45, dtype=np.float64)
        indicators = {
            "o": values,
            "c": values,
            "wt1": values,
            "wt2": np.zeros(45, dtype=np.float64),
            "smi": values,
            "smi_sig": np.zeros(45, dtype=np.float64),
            "mom": values,
            "sqz_on": np.zeros(45, dtype=bool),
        }

        def bullish_cross(_a, _b, bullish, _lookback):
            return 0 if bullish else None

        with (
            patch("scanner.build_log_renko", return_value=[(1.0, 1.0, 1.0, 1.0)] * 45),
            patch("scanner.compute_indicators", return_value=indicators),
            patch("scanner.last_cross_ago", side_effect=bullish_cross),
            patch("scanner.last_zero_turn_ago", return_value=None),
            patch("scanner.enrich_signal_metadata", return_value={
                "market_cap_available": 0,
                "sector_available": 0,
                "metadata_errors": 0,
            }),
        ):
            return scanner.scan_universe(
                history,
                brick_pct=2.0,
                lookback=3,
                source_label="test",
            )

    def test_closes_above_laguerre_lma_are_super_strength_setups(self):
        payload = self.run_two_of_three_buy_setup(np.linspace(100.0, 149.0, 50))

        self.assertEqual(payload["signals"][0]["signal"], "SUPER STRENGTH BUY SETUP")
        self.assertTrue(payload["signals"][0]["above_lma075"])
        self.assertEqual(payload["stats"]["super_strength_buy_setup"], 1)
        self.assertEqual(payload["stats"]["buy_setup"], 0)

    def test_closes_not_above_laguerre_lma_remain_buy_setups(self):
        payload = self.run_two_of_three_buy_setup(np.linspace(149.0, 100.0, 50))

        self.assertEqual(payload["signals"][0]["signal"], "BUY SETUP")
        self.assertFalse(payload["signals"][0]["above_lma075"])
        self.assertEqual(payload["stats"]["super_strength_buy_setup"], 0)
        self.assertEqual(payload["stats"]["buy_setup"], 1)


if __name__ == "__main__":
    unittest.main()
