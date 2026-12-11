"""CoinGecko public API client (works without a key; optional demo/pro key via env).

All data MATA reports from CoinGecko comes through this module, so every
figure in a memo is traceable to a live API response.
"""
import os
import time

import requests

BASE_URL = "https://api.coingecko.com/api/v3"
USER_AGENT = "MATA-Solana-Due-Diligence-Agent/1.0 (+https://github.com/BangkitNovendy11)"


class CoinGeckoError(Exception):
    pass


class CoinGeckoClient:
    def __init__(self, api_key=None, min_interval=2.0, timeout=25):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY", "")
        self.min_interval = min_interval
        self.timeout = timeout
        self.rate_limited = False  # set True if any call hits HTTP 429
        self._categories_cache = None
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        if self.api_key:
            # Demo keys use x-cg-demo-api-key; pro keys use x-cg-pro-api-key.
            header = (
                "x-cg-pro-api-key"
                if self.api_key.startswith("CG-")
                else "x-cg-demo-api-key"
            )
            self.session.headers.update({header: self.api_key})
        self._last_call = 0.0

    def _get(self, path, params=None, retries=3):
        """GET with politeness delay + exponential backoff on 429/5xx."""
        for attempt in range(retries):
            wait = self.min_interval - (time.time() - self._last_call)
            if wait > 0:
                time.sleep(wait)
            try:
                resp = self.session.get(
                    BASE_URL + path, params=params or {}, timeout=self.timeout
                )
            except requests.RequestException as exc:
                if attempt == retries - 1:
                    raise CoinGeckoError(f"network error on {path}: {exc}")
                time.sleep(2 ** attempt)
                continue
            self._last_call = time.time()
            if resp.status_code == 200:
                return resp.json()
            if resp.status_code == 429:
                self.rate_limited = True
            if resp.status_code in (429, 500, 502, 503) and attempt < retries - 1:
                # 429 windows are per-minute: wait it out instead of hammering.
                time.sleep(15 * (attempt + 1))
                continue
            if resp.status_code == 404:
                return None
            raise CoinGeckoError(f"{path} -> HTTP {resp.status_code}: {resp.text[:200]}")
        raise CoinGeckoError(f"{path} failed after {retries} retries")

    def ping(self):
        return self._get("/ping")

    def search(self, query):
        return self._get("/search", {"query": query}) or {}

    def coin_by_id(self, coin_id):
        return self._get(
            f"/coins/{coin_id}",
            {
                "localization": "false",
                "tickers": "false",
                "market_data": "true",
                "community_data": "false",
                "developer_data": "false",
                "sparkline": "false",
            },
        )

    def coin_by_contract(self, platform, address):
        """Resolve a token contract address to a CoinGecko coin (Solana: platform='solana')."""
        return self._get(f"/coins/{platform}/contract/{address}")

    def market_chart(self, coin_id, days=7):
        return self._get(
            f"/coins/{coin_id}/market_chart",
            {"vs_currency": "usd", "days": days},
        )

    def category_markets(self, category, per_page=5):
        """Top coins in the same CoinGecko category (for comparables)."""
        return self._get(
            "/coins/markets",
            {
                "vs_currency": "usd",
                "category": category,
                "order": "market_cap_desc",
                "per_page": per_page,
                "page": 1,
                "sparkline": "false",
                "price_change_percentage": "24h",
            },
        )

    def categories_list(self):
        """All CoinGecko categories (id + name) — used to map a coin's
        category names to the ids the /coins/markets endpoint wants.
        Cached per process: it never changes during a run."""
        if self._categories_cache is None:
            self._categories_cache = self._get("/coins/categories/list") or []
        return self._categories_cache

    def tickers(self, coin_id):
        """Exchanges listing the coin + per-exchange volume (liquidity context)."""
        return self._get(f"/coins/{coin_id}/tickers", {"page": 1})
