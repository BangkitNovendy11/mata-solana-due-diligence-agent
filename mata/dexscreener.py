"""DexScreener public API (no key) — supplementary DEX data.

Used when CoinGecko has no listing for a token, and to cross-check
liquidity/volume of the top Solana pair.
"""
import requests

BASE_URL = "https://api.dexscreener.com/latest/dex"
USER_AGENT = "MATA-Solana-Due-Diligence-Agent/1.0"


class DexScreenerError(Exception):
    pass


def token_pairs(mint, timeout=20):
    """Top Solana pairs for a mint, sorted by liquidity desc.

    Returns a list of dicts: dex, pair_address, price_usd, liquidity_usd,
    volume_24h, txns_24h, fdv, pair_created_at, url.
    """
    resp = requests.get(
        f"{BASE_URL}/tokens/{mint}",
        headers={"User-Agent": USER_AGENT},
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise DexScreenerError(f"HTTP {resp.status_code}")
    pairs = [
        p
        for p in resp.json().get("pairs", [])
        if p.get("chainId") == "solana"
    ]
    out = []
    for p in pairs:
        liq = (p.get("liquidity") or {}).get("usd") or 0
        vol = (p.get("volume") or {}).get("h24") or 0
        txns = (p.get("txns") or {}).get("h24") or {}
        out.append(
            {
                "dex": p.get("dexId"),
                "pair_address": p.get("pairAddress"),
                "price_usd": float(p.get("priceUsd") or 0),
                "liquidity_usd": float(liq),
                "volume_24h": float(vol),
                "txns_24h": (txns.get("buys") or 0) + (txns.get("sells") or 0),
                "fdv": p.get("fdv"),
                "pair_created_at": p.get("pairCreatedAt"),
                "url": p.get("url"),
            }
        )
    out.sort(key=lambda x: x["liquidity_usd"], reverse=True)
    return out
