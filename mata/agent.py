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
from .scoring import score_token, volatility_from_chart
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
            # Comparables: map category NAME -> id via /coins/categories/list,
            # prefer Solana-native categories, then meme.
            if categories:
                try:
                    cat_list = self.cg.categories_list()
                    name_to_id = {c["name"]: c["category_id"] for c in cat_list}
                    pref = ["Solana Ecosystem", "Solana Meme", "Meme",
                            "Decentralized Exchange (DEX)", "DeFi"]
                    ordered = [c for c in pref if c in categories] + [
                        c for c in categories if c not in pref
                    ]
                    for cat_name in ordered:
                        cat_id = name_to_id.get(cat_name)
                        if not cat_id:
                            continue
                        peers = self.cg.category_markets(cat_id, per_page=6) or []
                        peers = [p for p in peers if p.get("id") != coin["id"]]
                        if peers:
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
