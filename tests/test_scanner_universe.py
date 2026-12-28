import unittest
from unittest.mock import Mock, patch

import pandas as pd

import scanner


class UniverseTests(unittest.TestCase):
    @patch("scanner.requests.get")
    def test_fetches_and_normalizes_bse_active_scrips(self, get):
        response = Mock()
        response.json.return_value = [
            {"SCRIP_CD": 500325.0, "scrip_id": "RELIANCE", "ISIN_NUMBER": "INE002A01018"},
            {"SCRIP_CD": 500326.0, "scrip_id": "OTHER", "ISIN_NUMBER": ""},
        ]
        get.return_value = response

        universe = scanner.fetch_bse_equity_universe()

        self.assertEqual(universe[["id", "sym", "isin"]].to_dict("records"), [
            {"id": "500325", "sym": "RELIANCE", "isin": "INE002A01018"},
        ])
        self.assertEqual(get.call_args.kwargs["params"]["status"], "Active")
        response.raise_for_status.assert_called_once()

    def test_scans_current_listings_and_deduplicates_dual_listed_isins(self):
        dates = pd.date_range("2025-01-01", periods=40).strftime("%Y-%m-%d")
        history = pd.DataFrame({
            "date": dates,
            "ex": "NSE",
            "id": "AAA",
            "sym": "AAA",
            "isin": "INE000AAA000",
            "close": 100.0,
            "vol": 1000.0,
        })
        nse_universe = pd.DataFrame([{"sym": "AAA", "isin": "INE000AAA000"}])
        bse_universe = pd.DataFrame([
            {"id": "500001", "sym": "AAA", "isin": "INE000AAA000"},
            {"id": "500002", "sym": "ONLYBSE", "isin": "INE000BBB000"},
        ])

        payload = scanner.scan_universe(
            history,
            brick_pct=2.0,
            lookback=3,
            source_label="test",
            nse_universe=nse_universe,
            bse_universe=bse_universe,
        )

        self.assertEqual(payload["stats"]["total_scanned"], 2)
        self.assertEqual(payload["stats"]["nse_count"], 1)
        self.assertEqual(payload["stats"]["bse_only_count"], 1)
        self.assertEqual(payload["stats"]["history_count"], 1)
        self.assertEqual(payload["stats"]["no_history"], 1)
        self.assertEqual(payload["stats"]["universe_complete"], True)


if __name__ == "__main__":
    unittest.main()
