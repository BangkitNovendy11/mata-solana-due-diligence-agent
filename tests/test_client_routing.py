"""Offline tests: CoinGecko key routing + scoring helpers (no network).

A Pro/Analyst key (CG-...) is rejected by the public host (error 10010),
so the client must route it to pro-api.coingecko.com. Demo/no key stay
on the public host.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mata.coingecko import PRO_BASE_URL, PUBLIC_BASE_URL, CoinGeckoClient  # noqa: E402
from mata.scoring import max_drawdown_from_chart  # noqa: E402


def test_pro_key_routes_to_pro_host():
    c = CoinGeckoClient(api_key="CG-not-a-real-key")
    assert c.is_pro and c.base_url == PRO_BASE_URL
    assert c.session.headers.get("x-cg-pro-api-key") == "CG-not-a-real-key"


def test_demo_and_no_key_stay_public():
    c = CoinGeckoClient(api_key="demo-key")
    assert not c.is_pro and c.base_url == PUBLIC_BASE_URL
    assert c.session.headers.get("x-cg-demo-api-key") == "demo-key"
    c = CoinGeckoClient(api_key="")
    assert not c.is_pro and c.base_url == PUBLIC_BASE_URL


def test_onchain_endpoints_require_pro():
    c = CoinGeckoClient(api_key="")
    assert c.onchain_token("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263") is None
    assert c.onchain_pools("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263") is None


def test_max_drawdown():
    prices = [[i, p] for i, p in enumerate([10, 12, 9, 11, 6, 8, 8, 8, 8, 8, 8])]
    assert abs(max_drawdown_from_chart(prices) - 50.0) < 0.01
    assert max_drawdown_from_chart([[0, 1.0]]) is None


if __name__ == "__main__":
    test_pro_key_routes_to_pro_host()
    test_demo_and_no_key_stay_public()
    test_onchain_endpoints_require_pro()
    test_max_drawdown()
    print("OK: routing + drawdown tests pass")
