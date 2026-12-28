import unittest
from unittest.mock import Mock, patch

import pandas as pd

import scanner


class ScreenerMetadataTests(unittest.TestCase):
    def test_parses_market_cap_and_sector_link(self):
        page = """
            <div>Market Cap <span>₹ 12,345.67 Cr.</span></div>
            <a href="/market/industry/industrial-products/" title="Industry">Industrial Products</a>
        """

        self.assertEqual(scanner.parse_screener_metadata(page), {
            "market_cap_cr": 12345.67,
            "sector": "Industrial Products",
        })

    @patch("scanner.requests.Session")
    def test_uses_screener_when_bse_listing_has_no_market_cap(self, session_factory):
        screener_session = Mock()
        response = Mock()
        response.text = """
            <div>Market Cap <span>₹ 250 Cr.</span></div>
            <a href="/market/industry/industrials/" title="Industry">Industrials</a>
        """
        screener_session.get.return_value = response
        session_factory.return_value = screener_session

        signals = [{
            "sym": "ONLYBSE",
            "ex": "BSE",
            "id": "500001",
            "close": 100.0,
            "market_cap_cr": None,
            "sector": None,
        }]
        bse_universe = pd.DataFrame([{
            "id": "500001",
            "sym": "ONLYBSE",
            "sector": "",
            "issuedSize": "",
            "marketCap": "",
        }])

        stats = scanner.enrich_signal_metadata(signals, bse_universe)

        self.assertEqual(signals[0]["market_cap_cr"], 250.0)
        self.assertEqual(signals[0]["sector"], "Industrials")
        self.assertEqual(stats["market_cap_available"], 1)
        self.assertEqual(stats["sector_available"], 1)


if __name__ == "__main__":
    unittest.main()
