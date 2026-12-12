"""MATA — Solana Token Due-Diligence Agent.

Autonomous loop per token:
  plan   -> resolve the input (ticker or mint) to a CoinGecko coin + mint address
  execute -> fetch live market data (CoinGecko), on-chain facts (Solana RPC),
             DEX liquidity (DexScreener), 7d history + category peers
  iterate -> score against the rule set, write a memo with sourced figures
"""
import json
import os
import re
import time
from datetime import datetime, timezone

from . import dexscreener
from .coingecko import CoinGeckoClient, CoinGeckoError
from .memo import build_memo
from .scoring import max_drawdown_from_chart, score_token, volatility_from_chart
from .solana import SolanaClient

BASE58_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class AgentError(Exception):
    pass


class MataAgent:
    def __init__(self, coingecko=None, solana=None, out_dir="memos"):
        self.cg = coingecko or CoinGeckoClient()
        self.sol = solana or SolanaClient()
        self.out_dir = out_dir
        os.makedirs(out_dir, exist_ok=True)

    # --- planning: resolve input to coin + mint ---
    def resolve(self, query):
        """Returns (coin_data_or_None, mint_or_None, display_name)."""
        query = query.strip()
        if BASE58_RE.match(query):
            # Mint address: try CoinGecko contract lookup first.
            coin = None
            try:
                coin = self.cg.coin_by_contract("solana", query)
            except CoinGeckoError:
                coin = None
            if coin:
                return coin, query, coin.get("name") or query
            # Unlisted on CoinGecko: identify via DexScreener (name/symbol only).
            try:
                import requests

                r = requests.get(
                    f"https://api.dexscreener.com/latest/dex/tokens/{query}",
                    headers={"User-Agent": "MATA/1.0"},
                    timeout=20,
                )
                if r.status_code == 200:
                    for p in r.json().get("pairs", []):
                        if p.get("chainId") == "solana":
                            bt = p.get("baseToken") or {}
                            label = bt.get("name") or query
                            sym = (bt.get("symbol") or "").upper()
                            return None, query, f"{label} ({sym})" if sym else label
            except Exception:
                pass
            return None, query, query
        # Ticker / name: CoinGecko search.
        results = self.cg.search(query)
        coins = results.get("coins", []) if results else []
        if not coins:
            raise AgentError(f"No CoinGecko match for '{query}' and it is not a mint address.")
        # Prefer exact symbol match, else first result.
        q = query.lower()
        pick = None
        for c in coins:
            if c.get("symbol", "").lower() == q:
                pick = c
                break
        pick = pick or coins[0]
        coin = self.cg.coin_by_id(pick["id"])
        if not coin:
            raise AgentError(f"CoinGecko coin '{pick['id']}' could not be loaded.")
        mint = None
        platforms = coin.get("platforms") or {}
        mint = platforms.get("solana")
        return coin, mint, coin.get("name") or pick.get("name")

    # --- execution: gather all evidence ---
    def gather(self, coin, mint):
        ev = {"coingecko": coin, "mint": mint}
        if coin:
            categories = coin.get("categories") or []
            ev["category"] = categories[0] if categories else None
            chart = None
            try:
                chart = self.cg.market_chart(coin["id"], days=7)
            except CoinGeckoError:
                chart = None
            if chart:
                ev["volatility_7d_pct"] = volatility_from_chart(chart.get("prices"))
            # 30-day history for peak-to-trough drawdown: catches tokens
            # that already crashed this month even if the last 7d look calm.
            try:
                chart30 = self.cg.market_chart(coin["id"], days=30)
            except CoinGeckoError:
                chart30 = None
            if chart30:
                ev["max_drawdown_30d_pct"] = max_drawdown_from_chart(
                    chart30.get("prices")
                )
            # Exchange depth: how many exchanges list it, deepest market.
            try:
                tick = self.cg.tickers(coin["id"]) or {}
                rows = tick.get("tickers") or []
                if rows:
                    def _vol(r):
                        return (r.get("converted_volume") or {}).get("usd") or 0

                    top = max(rows, key=_vol)
                    ev["tickers_summary"] = {
                        "exchange_count": len(
                            {(r.get("market") or {}).get("identifier") for r in rows}
                        ),
                        "capped": len(rows) >= 100,
                        "top_exchange": (top.get("market") or {}).get("name"),
                        "top_exchange_volume_usd": _vol(top),
                    }
            except CoinGeckoError:
                pass
            # Comparables: map category NAME -> id via /coins/categories/list.
            # Prefer the NARROWEST category the coin belongs to (a meme
            # coin's peers are other meme coins, not USDT/SOL), and drop
            # stablecoins/wrapped majors that pollute ecosystem categories.
            if categories:
                try:
                    cat_list = self.cg.categories_list()
                    name_to_id = {c["name"]: c["category_id"] for c in cat_list}
                    pref = ["Solana Meme", "Meme", "Dog-Themed",
                            "Decentralized Exchange (DEX)", "DeFi",
                            "Solana Ecosystem"]
                    ordered = [c for c in pref if c in categories] + [
                        c for c in categories if c not in pref
                    ]
                    not_peers = {
                        "tether", "usd-coin", "usds", "dai", "wrapped-bitcoin",
                        "wrapped-ether", "solana", "bitcoin", "ethereum",
                    }
                    for cat_name in ordered:
                        cat_id = name_to_id.get(cat_name)
                        if not cat_id:
                            continue
                        peers = self.cg.category_markets(cat_id, per_page=10) or []
                        peers = [
                            p for p in peers
                            if p.get("id") != coin["id"]
                            and p.get("id") not in not_peers
                        ]
                        if len(peers) >= 3:
                            ev["category"] = cat_name
                            ev["comparables"] = peers[:5]
                            break
                except CoinGeckoError:
                    ev["comparables"] = []
        if mint:
            try:
                ev["onchain"] = self.sol.mint_info(mint)
            except Exception:
                ev["onchain"] = None
            try:
                ev["onchain_supply"] = self.sol.token_supply(mint)
            except Exception:
                ev["onchain_supply"] = None
            holders, top10 = self.sol.largest_holders(mint)
            ev["holders"] = holders
            ev["holders_top10_pct"] = top10
            try:
                pairs = dexscreener.token_pairs(mint)
                ev["dex_top_pair"] = pairs[0] if pairs else None
            except Exception:
                ev["dex_top_pair"] = None
            # CoinGecko onchain (Analyst/Pro): total DEX reserve across
            # ALL pools — the honest liquidity number. None on free tier.
            try:
                oc = self.cg.onchain_token(mint)
                attrs = ((oc or {}).get("data") or {}).get("attributes") or {}
                if attrs:
                    def _f(v):
                        try:
                            return float(v)
                        except (TypeError, ValueError):
                            return None

                    pools = self.cg.onchain_pools(mint) or {}
                    pool_rows = pools.get("data") or []
                    ev["coingecko_onchain"] = {
                        "total_reserve_usd": _f(attrs.get("total_reserve_in_usd")),
                        "fdv_usd": _f(attrs.get("fdv_usd")),
                        "dex_volume_24h_usd": _f(
                            (attrs.get("volume_usd") or {}).get("h24")
                        ),
                        "pools_count": len(pool_rows) or None,
                        "top_pool": (
                            (pool_rows[0].get("attributes") or {}).get("name")
                            if pool_rows else None
                        ),
                        "top_pool_reserve_usd": _f(
                            (pool_rows[0].get("attributes") or {}).get(
                                "reserve_in_usd"
                            )
                        ) if pool_rows else None,
                    }
            except CoinGeckoError:
                ev["coingecko_onchain"] = None
        return ev

    # --- iteration: score + memo ---
    def run(self, query, verbose=True):
        def log(msg):
            if verbose:
                print(msg, flush=True)

        log(f"[plan] resolving {query!r} ...")
        coin, mint, name = self.resolve(query)
        symbol = (coin or {}).get("symbol", "").upper() if coin else ""
        if not symbol:
            m = re.search(r"\(([A-Za-z0-9]{2,12})\)\s*$", name)
            symbol = m.group(1).upper() if m else "?"
        log(f"[plan] -> {name} (CoinGecko: {'yes' if coin else 'no'}, mint: {mint or 'unknown'})")
        log("[execute] fetching live CoinGecko market data ...")
        ev = self.gather(coin, mint)
        ev["coingecko_unavailable"] = coin is None and self.cg.rate_limited
        log("[execute] fetching Solana on-chain facts + DEX liquidity ...")
        score, verdict, flags = score_token(ev)
        log(f"[iterate] score {score}/100 -> {verdict} ({len(flags)} flags)")
        report = {
            "name": name,
            "symbol": symbol,
            "mint": mint,
            "coingecko": coin,
            "onchain": ev.get("onchain"),
            "onchain_supply": ev.get("onchain_supply"),
            "dex_top_pair": ev.get("dex_top_pair"),
            "holders_top10_pct": ev.get("holders_top10_pct"),
            "volatility_7d_pct": ev.get("volatility_7d_pct"),
            "max_drawdown_30d_pct": ev.get("max_drawdown_30d_pct"),
            "tickers_summary": ev.get("tickers_summary"),
            "coingecko_onchain": ev.get("coingecko_onchain"),
            "coingecko_tier": "analyst/pro" if self.cg.is_pro else "public",
            "comparables": ev.get("comparables"),
            "category": ev.get("category"),
            "score": score,
            "verdict": verdict,
            "flags": flags,
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        memo = build_memo(report)
        slug = re.sub(r"[^a-z0-9]+", "-", symbol.lower()).strip("-")
        if not slug or slug == "?":
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "token"
        memo_path = os.path.join(self.out_dir, f"memo-{slug}.md")
        with open(memo_path, "w") as f:
            f.write(memo)
        json_path = memo_path.replace(".md", ".json")
        with open(json_path, "w") as f:
            json.dump(
                {
                    k: v
                    for k, v in report.items()
                    if k not in ("coingecko",)
                },
                f,
                indent=2,
                default=str,
            )
        log(f"[done] memo -> {memo_path}")
        return report, memo_path
