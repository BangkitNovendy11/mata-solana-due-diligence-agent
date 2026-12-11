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
[iterate] score 90/100 -> PASS (4 flags)
[done] memo -> memos/memo-bonk.md
BONK: PASS 90/100 -> memos/memo-bonk.md
```

The memo answers the questions that actually lose people money:

- **Can the supply be inflated?** — mint authority live or renounced (Solana RPC).
- **Can balances be frozen?** — freeze authority (Solana RPC).
- **Who owns it?** — top-10 holder concentration (Solana RPC; marked
  unavailable when the public RPC rate-limits the call — never faked).
- **Is there real liquidity?** — top Solana DEX pair on DexScreener.
- **Is the price real?** — live price, market cap, FDV, volume, 24h/7d/30d
  moves, drawdown from ATH, 7-day volatility (CoinGecko API).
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
| `GET /coins/categories/list` + `GET /coins/markets?category=…` | Same-category comparables |
| `GET /coins/{id}/tickers` | (available in the client for exchange context) |

Calls are spaced ≥2s apart with exponential backoff on HTTP 429, so the free
public tier stays inside its limits. An optional `COINGECKO_API_KEY`
(Demo or Pro key) raises the limits — see `.env.example`. **Never commit a
real key.**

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

Generated live on 11 Dec 2026 (in `memos/`):

| Token | Verdict | Score | Why |
|---|---|---|---|
| SOL | 🟢 PASS | 100/100 | No flags |
| JUP | 🟢 PASS | 97/100 | Minor flags only |
| BONK | 🟢 PASS | 90/100 | Thin top DEX pair, −96.8% from ATH |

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
python3 tests/test_smoke.py   # runs MATA on BONK against the live APIs
```

## License

MIT — see [LICENSE](LICENSE).

---

*MATA is automated research, not financial advice. Verify before putting money in.*
*Market data: [CoinGecko API](https://www.coingecko.com/en/api).*
