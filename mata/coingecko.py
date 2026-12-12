"""CoinGecko API client (public tier without a key; Demo/Pro key via env).

All data MATA reports from CoinGecko comes through this module, so every
figure in a memo is traceable to a live API response.

Key routing matters: a Pro/Analyst key (``CG-...``) is REJECTED by the
public host with error 10010 ("change your root URL to
pro-api.coingecko.com"), so the client picks the host from the key type:
  - no key / Demo key -> https://api.coingecko.com/api/v3
  - Pro/Analyst key   -> https://pro-api.coingecko.com/api/v3
    (unlocks the onchain/GeckoTerminal endpoints used for DEX reserves)
"""
import os
import time

import requests

PUBLIC_BASE_URL = "https://api.coingecko.com/api/v3"
PRO_BASE_URL = "https://pro-api.coingecko.com/api/v3"
# Back-compat alias (older imports referenced BASE_URL).
BASE_URL = PUBLIC_BASE_URL
USER_AGENT = "MATA-Solana-Due-Diligence-Agent/1.0 (+https://github.com/BangkitNovendy11)"


class CoinGeckoError(Exception):
    pass


class CoinGeckoClient:
    def __init__(self, api_key=None, min_interval=None, timeout=25):
        self.api_key = api_key or os.environ.get("COINGECKO_API_KEY", "")
        # Pro/Analyst keys are issued with a CG- prefix; Demo keys are not.
        self.is_pro = bool(self.api_key) and self.api_key.startswith("CG-")
        self.base_url = PRO_BASE_URL if self.is_pro else PUBLIC_BASE_URL
        if min_interval is None:
            # Analyst allows 500 req/min; stay polite but don't crawl.
            # The keyless public tier needs the slower spacing.
            min_interval = 0.6 if self.is_pro else 2.0
        self.min_interval = min_interval
        self.timeout = timeout
        self.rate_limited = False  # set True if any call hits HTTP 429
        self._categories_cache = None
        self.session = requests.Session()
        self.session.headers.update(
            {"User-Agent": USER_AGENT, "Accept": "application/json"}
        )
        if self.api_key:
            header = "x-cg-pro-api-key" if self.is_pro else "x-cg-demo-api-key"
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
                    self.base_url + path, params=params or {}, timeout=self.timeout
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
                # Sentiment + watchlist size: cheap transparency signals
                # for the memo (how many people actually track this coin).
                "community_data": "true",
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
        """Exchanges listing the coin + per-exchange volume (liquidity context).

        Page 1 holds up to 100 tickers sorted by volume — enough to count
        listings and find the deepest centralised market.
        """
        return self._get(f"/coins/{coin_id}/tickers", {"page": 1})

    # --- Analyst/Pro-only onchain (GeckoTerminal) endpoints ---
    # These 401/403 on the public tier, so they return None without a
    # Pro key and the agent falls back to DexScreener for DEX liquidity.

    def onchain_token(self, mint, network="solana"):
        """CoinGecko onchain token view: total DEX reserve across ALL
        pools, onchain FDV and 24h DEX volume for a mint. Pro only."""
        if not self.is_pro:
            return None
        return self._get(f"/onchain/networks/{network}/tokens/{mint}")

    def onchain_pools(self, mint, network="solana"):
        """Top DEX pools for a mint (name, reserve, 24h volume). Pro only."""
        if not self.is_pro:
            return None
        return self._get(
            f"/onchain/networks/{network}/tokens/{mint}/pools", {"page": 1}
        )
