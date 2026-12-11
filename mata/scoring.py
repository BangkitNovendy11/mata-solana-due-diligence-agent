"""Risk scoring for a token due-diligence report.

Score starts at 100; every flag deducts points and carries a human-readable
explanation. Nothing is invented: a flag only fires on data actually fetched.
"""
import math


def _pct(n):
    return None if n is None else round(float(n), 2)


def score_token(evidence):
    """evidence: dict assembled by the agent. Returns (score, verdict, flags).

    Flags are dicts: {"severity": "critical|warning|info", "text": ...}.
    Verdict: PASS (>=80), CAUTION (50-79), AVOID (<50).
    """
    score = 100
    flags = []
    cg = evidence.get("coingecko") or {}
    md = cg.get("market_data") or {}
    onchain = evidence.get("onchain") or {}
    dex = evidence.get("dex_top_pair") or {}
    holders_top10_pct = evidence.get("holders_top10_pct")

    def deduct(points, severity, text):
        nonlocal score
        score -= points
        flags.append({"severity": severity, "text": text})

    # --- Mint / freeze authority (on-chain, most important) ---
    if onchain.get("mint_authority") is not None:
        deduct(
            30,
            "critical",
            f"Mint authority is still LIVE ({onchain['mint_authority'][:8]}...): "
            "supply can be inflated at any time.",
        )
    elif onchain.get("mint_authority") is None and onchain:
        flags.append(
            {
                "severity": "info",
                "text": "Mint authority renounced — no new supply can be created.",
            }
        )
    if onchain.get("freeze_authority") is not None:
        deduct(
            15,
            "critical",
            "Freeze authority is still LIVE: holder balances can be frozen.",
        )
    elif onchain.get("freeze_authority") is None and onchain:
        flags.append(
            {"severity": "info", "text": "No freeze authority — balances cannot be frozen."}
        )

    # --- Holder concentration ---
    if holders_top10_pct is not None:
        if holders_top10_pct > 60:
            deduct(
                20,
                "critical",
                f"Top 10 holders own {holders_top10_pct:.1f}% of supply — "
                "extreme concentration, dump risk.",
            )
        elif holders_top10_pct > 40:
            deduct(
                10,
                "warning",
                f"Top 10 holders own {holders_top10_pct:.1f}% of supply.",
            )

    # --- Liquidity (top Solana DEX pair only; CEX depth is NOT in this number) ---
    liq = dex.get("liquidity_usd")
    if liq is not None:
        if liq < 50_000:
            deduct(
                15,
                "warning",
                f"Top Solana DEX pair liquidity is only ${liq:,.0f} — thin, easy to move price.",
            )
        elif liq < 250_000:
            deduct(5, "warning", f"Top Solana DEX pair liquidity is ${liq:,.0f} — modest (DEX only; centralised-exchange depth may be deeper).")

    # --- Volume vs market cap ---
    mcap = (md.get("market_cap") or {}).get("usd")
    vol24 = (md.get("total_volume") or {}).get("usd")
    if mcap and vol24:
        ratio = vol24 / mcap * 100
        if ratio < 1:
            deduct(
                8,
                "warning",
                f"24h volume is only {ratio:.2f}% of market cap — illiquid vs size.",
            )

    # --- Volatility (7d, from CoinGecko market chart) ---
    vol = evidence.get("volatility_7d_pct")
    if vol is not None and vol > 15:
        deduct(5, "warning", f"7-day price volatility is {vol:.1f}% — very choppy.")

    # --- Drawdown from ATH ---
    ath_chg = (md.get("ath_change_percentage") or {}).get("usd")
    if ath_chg is not None and ath_chg < -95:
        deduct(5, "warning", f"Price is {ath_chg:.1f}% below all-time high.")

    # --- FDV vs market cap (future unlock overhang) ---
    fdv = (md.get("fully_diluted_valuation") or {}).get("usd")
    if mcap and fdv and fdv > 3 * mcap:
        deduct(
            10,
            "warning",
            f"Fully diluted valuation (${fdv:,.0f}) is {fdv / mcap:.1f}x market cap — "
            "large future supply overhang.",
        )

    # --- CoinGecko listing ---
    if not cg:
        if evidence.get("coingecko_unavailable"):
            flags.append(
                {
                    "severity": "info",
                    "text": "CoinGecko data was unavailable this run (API rate limit) — "
                    "this memo uses DexScreener + Solana RPC only. Re-run to get the full picture.",
                }
            )
        else:
            deduct(
                15,
                "warning",
                "Token is NOT listed on CoinGecko — no audited market data, "
                "higher chance of being a fresh/unknown mint.",
            )

    # --- Links / transparency ---
    links = (cg.get("links") or {}) if cg else {}
    homepage = [h for h in (links.get("homepage") or []) if h]
    if cg and not homepage:
        deduct(3, "info", "No homepage listed on CoinGecko.")

    score = max(0, min(100, score))
    verdict = "PASS" if score >= 80 else ("CAUTION" if score >= 50 else "AVOID")
    return score, verdict, flags


def volatility_from_chart(prices):
    """7d volatility = std dev of hourly log returns, annualised-ish to %/day.

    prices: list of [timestamp_ms, price]. Returns daily volatility %.
    """
    if not prices or len(prices) < 10:
        return None
    vals = [p[1] for p in prices if p[1] and p[1] > 0]
    if len(vals) < 10:
        return None
    rets = [math.log(vals[i] / vals[i - 1]) for i in range(1, len(vals))]
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / len(rets)
    hourly_std = math.sqrt(var)
    # ~24 hourly steps per day
    return hourly_std * math.sqrt(24) * 100
