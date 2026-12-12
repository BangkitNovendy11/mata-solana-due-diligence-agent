# MATA — Solana Token Due-Diligence Agent

> **Give it a ticker or a mint address. It writes the memo you wish you had
> read before you bought.**

MATA is an autonomous research agent for Solana tokens. It plans its own data
gathering, pulls **live market data from the CoinGecko API**, reads the mint
account and holder data **directly from Solana RPC**, cross-checks DEX
liquidity on DexScreener, scores the token against a fixed, transparent rule
set, and writes a due-diligence memo in which **every figure links to the
data behind it**.

Built for the **Long Tail hackathon — AI Agents with CoinGecko Data**
(CoinGecko × Superteam Earn), 1–15 Dec 2026. Built entirely during the
hackathon; this is a new project, not a re-skin of anything existing.

![MATA terminal run](docs/screenshot-terminal.png)
![MATA memo](docs/screenshot-memo.png)

## What it does

```
$ python3 agent.py BONK
[plan] resolving 'BONK' ...
[plan] -> Bonk (CoinGecko: yes, mint: DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263)
[execute] fetching live CoinGecko market data ...
[execute] fetching Solana on-chain facts + DEX liquidity ...
[iterate] score 95/100 -> PASS (5 flags)
[done] memo -> memos/memo-bonk.md
BONK: PASS 95/100 -> memos/memo-bonk.md
```

The memo answers the questions that actually lose people money:

- **Can the supply be inflated?** — mint authority live or renounced (Solana RPC).
- **Can balances be frozen?** — freeze authority (Solana RPC).
- **Who owns it?** — top-10 holder concentration (Solana RPC; marked
  unavailable when the public RPC rate-limits the call — never faked).
- **Is there real liquidity?** — total DEX reserve across *all* pools
  (CoinGecko onchain, Analyst/Pro), top pair on DexScreener, and exchange
  listings/depth from CoinGecko tickers.
- **Is the price real?** — live price, market cap, FDV, volume, 24h/7d/30d
  moves, drawdown from ATH, 7-day volatility, 30-day peak-to-trough
  drawdown (CoinGecko API).
- **How does it compare?** — same-category peers by market cap (CoinGecko API).

Verdict: **PASS** (≥80), **CAUTION** (50–79) or **AVOID** (<50), with every
deduction explained in plain language.

## Quick start

```bash
git clone <repo-url>
cd long-tail-ai-agents
pip install -r requirements.txt

# One token (ticker or mint address)
python3 agent.py BONK
python3 agent.py DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263

# A whole watchlist, autonomously
python3 agent.py --watchlist watchlist.txt
```

No API key required. Memos land in `memos/` as Markdown (+ a JSON summary
next to each memo).

## How CoinGecko API is used

CoinGecko data is the core of the product — the memo cannot exist without it:

| Call | What it powers |
|---|---|
| `GET /search` | Resolving a ticker to a CoinGecko coin |
| `GET /coins/{id}` | Price, market cap, FDV, volume, price changes, ATH, supply, rank, categories, links |
| `GET /coins/solana/contract/{address}` | Resolving a Solana mint address to a coin |
| `GET /coins/{id}/market_chart?days=7` | 7-day volatility (std dev of hourly log returns) |
| `GET /coins/{id}/market_chart?days=30` | 30-day peak-to-trough max drawdown |
| `GET /coins/categories/list` + `GET /coins/markets?category=…` | Same-category comparables (narrowest category first) |
| `GET /coins/{id}/tickers` | Exchange listings count + deepest centralised market |
| `GET /onchain/networks/solana/tokens/{mint}` *(Analyst/Pro)* | Total DEX reserve across all pools, onchain FDV, DEX volume |
| `GET /onchain/networks/solana/tokens/{mint}/pools` *(Analyst/Pro)* | Top DEX pools by reserve |

Calls are spaced with exponential backoff on HTTP 429 (≥2s on the free
public tier, 0.6s with an Analyst/Pro key at 500 req/min). An optional
`COINGECKO_API_KEY` raises the limits — see `.env.example`. Key routing is
automatic and matters: a Pro/Analyst key (`CG-…`) is rejected by the public
host (error 10010), so MATA sends it to `pro-api.coingecko.com` with the
`x-cg-pro-api-key` header, which also unlocks the onchain endpoints above;
Demo keys and keyless runs stay on `api.coingecko.com` and fall back to
DexScreener for DEX liquidity. **Never commit a real key.**

Data attribution: every figure in a memo links to its CoinGecko coin page, per
the [CoinGecko attribution guide](https://brand.coingecko.com).

## How Solana is used

Solana is not a label on this project — the on-chain checks are the sharpest
part of the memo:

- `getAccountInfo` (parsed) on the mint: **decimals, mint authority,
  freeze authority** — the two flags that catch most rugs.
- `getTokenSupply`: on-chain supply, cross-checked against CoinGecko's
  circulating/total supply.
- `getTokenLargestAccounts`: top-10 holder concentration (best effort —
  public RPCs rate-limit this call, and the memo says so instead of
  inventing a number).
- DexScreener (Solana pairs) for top-pair liquidity, 24h volume and
  transaction count.

Read-only throughout: MATA never sends a transaction, never touches a wallet,
never asks for a private key.

## How the agent operates autonomously

MATA runs a plan → execute → iterate loop with no human in the middle:

1. **Plan.** It resolves the input itself: ticker → CoinGecko search → coin;
   mint address → CoinGecko contract lookup → DexScreener fallback when the
   token is unlisted. It picks which sources to consult based on what it
   found.
2. **Execute.** It fetches market data, 7-day history, category peers,
   on-chain mint facts, holder data and DEX liquidity, cross-checking the
   same fact across sources (e.g. supply from CoinGecko vs Solana RPC).
3. **Iterate.** It scores the token against the fixed rule set in
   `mata/scoring.py`, writes the memo, and — in `--watchlist` mode — moves
   on to the next token by itself, logging a verdict line per token.
   Anything it could not fetch is marked `n/a` or "unavailable", never
   invented.

## Example memos

Generated live on 12 Dec 2026 with the complimentary Analyst key (in `memos/`):

| Token | Verdict | Score | Why |
|---|---|---|---|
| SOL | 🟢 PASS | 100/100 | No flags |
| JUP | 🟢 PASS | 97/100 | Minor flags only |
| BONK | 🟢 PASS | 95/100 | −96.7% from ATH; $1.30M total DEX reserve, 70+ exchange listings |

## Demo video

`demo/mata-demo.mp4` (≤3 min) — a real run: BONK memo end-to-end, then the
watchlist run over SOL / JUP / BONK.

## Project structure

```
agent.py                  CLI entry point
mata/
  agent.py                orchestration: plan -> execute -> iterate
  coingecko.py            CoinGecko client (rate-limit aware)
  solana.py               Solana RPC client (read-only)
  dexscreener.py          DexScreener client (DEX liquidity)
  scoring.py              transparent risk rule set
  memo.py                 memo builder (every figure sourced)
memos/                    example memos generated live
tests/test_smoke.py       end-to-end smoke test (live APIs)
watchlist.txt             sample watchlist
demo/                     demo video + frame generator
docs/                     screenshots
```

## Tests

```bash
python3 tests/test_smoke.py          # runs MATA on BONK against the live APIs
python3 tests/test_client_routing.py # offline: Pro/Demo key host routing
```

## License

MIT — see [LICENSE](LICENSE).

---

*MATA is automated research, not financial advice. Verify before putting money in.*
*Market data: [CoinGecko API](https://www.coingecko.com/en/api).*
