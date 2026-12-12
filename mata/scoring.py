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

    # --- Liquidity ---
    # Best available DEX picture wins: CoinGecko onchain total reserve
    # across ALL pools (Analyst/Pro) beats a single DexScreener pair,
    # which understates liquidity for tokens split over many pools.
    # A thin DEX picture also matters less when deep centralised markets
    # exist (24h volume across exchanges), so the deduction is softened
    # — transparently, in the flag text — when that volume is real.
    onchain_cg = evidence.get("coingecko_onchain") or {}
    total_reserve = onchain_cg.get("total_reserve_usd")
    liq = dex.get("liquidity_usd")
    vol24_all = (md.get("total_volume") or {}).get("usd")
    deep_cex = bool(vol24_all and vol24_all >= 1_000_000)
    if total_reserve is not None:
        if total_reserve < 50_000:
            deduct(
                15,
                "warning",
                f"Total DEX reserve across all pools is only ${total_reserve:,.0f} "
                "(CoinGecko onchain) — thin, easy to move price.",
            )
        elif total_reserve < 250_000:
            deduct(
                5,
                "warning",
                f"Total DEX reserve across all pools is ${total_reserve:,.0f} "
                "(CoinGecko onchain) — modest.",
            )
        else:
            flags.append(
                {
                    "severity": "info",
                    "text": f"DEX liquidity is real: ${total_reserve:,.0f} total reserve "
                    f"across {onchain_cg.get('pools_count') or 'multiple'} pools "
                    "(CoinGecko onchain), not just one pair.",
                }
            )
    elif liq is not None:
        if liq < 50_000 and not deep_cex:
            deduct(
                15,
                "warning",
                f"Top Solana DEX pair liquidity is only ${liq:,.0f} — thin, easy to move price.",
            )
        elif liq < 250_000 and not deep_cex:
            deduct(5, "warning", f"Top Solana DEX pair liquidity is ${liq:,.0f} — modest (DEX only; centralised-exchange depth may be deeper).")
        elif liq < 250_000 and deep_cex:
            flags.append(
                {
                    "severity": "info",
                    "text": f"Top Solana DEX pair is modest (${liq:,.0f}), but 24h volume "
                    f"across exchanges is ${vol24_all:,.0f} — the real depth is centralised.",
                }
            )

    # --- Exchange listings (CoinGecko tickers) ---
    tickers = evidence.get("tickers_summary") or {}
    if tickers.get("exchange_count"):
        top = tickers.get("top_exchange")
        top_vol = tickers.get("top_exchange_volume_usd")
        text = f"Listed on {tickers['exchange_count']} exchanges (CoinGecko tickers"
        if tickers.get("capped"):
            text += ", first page only — likely more"
        text += ")"
        if top and top_vol:
            text += f"; deepest market {top} at ${top_vol:,.0f} 24h volume"
        text += "."
        flags.append({"severity": "info", "text": text})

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

    # --- 30-day max drawdown (peak-to-trough, CoinGecko market chart) ---
    dd30 = evidence.get("max_drawdown_30d_pct")
    if dd30 is not None and dd30 > 50:
        deduct(
            5,
            "warning",
            f"Price fell {dd30:.0f}% peak-to-trough within the last 30 days — "
            "recent buyers are deep underwater.",
        )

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


def max_drawdown_from_chart(prices):
    """Worst peak-to-trough fall (%) inside a market_chart price series.

    prices: list of [timestamp_ms, price]. Returns a positive % or None.
    """
    if not prices or len(prices) < 10:
        return None
    peak = None
    worst = 0.0
    for point in prices:
        p = point[1]
        if not p or p <= 0:
            continue
        if peak is None or p > peak:
            peak = p
        elif peak:
            worst = max(worst, (peak - p) / peak * 100)
    return worst or None
