#!/usr/bin/env python3
"""MATA — Solana Token Due-Diligence Agent (CLI).

Usage:
    python3 agent.py BONK                 # memo for a ticker
    python3 agent.py <mint address>       # memo for a Solana mint
    python3 agent.py --watchlist watchlist.txt   # memos for every token in the file
    python3 agent.py SOL --out memos --quiet

No keys required (CoinGecko public tier + public Solana RPC).
Set COINGECKO_API_KEY for higher limits, SOLANA_RPC_URL for a custom RPC.
"""
import argparse
import sys

from mata.agent import AgentError, MataAgent


def main():
    parser = argparse.ArgumentParser(description="MATA — Solana token due-diligence agent")
    parser.add_argument("query", nargs="?", help="ticker (e.g. BONK) or Solana mint address")
    parser.add_argument("--watchlist", help="file with one ticker/mint per line")
    parser.add_argument("--out", default="memos", help="output directory for memos")
    parser.add_argument("--quiet", action="store_true", help="less console output")
    args = parser.parse_args()

    if not args.query and not args.watchlist:
        parser.error("give a ticker/mint or --watchlist")

    agent = MataAgent(out_dir=args.out)
    queries = []
    if args.watchlist:
        with open(args.watchlist) as f:
            queries = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
    if args.query:
        queries.append(args.query)

    failed = 0
    for q in queries:
        try:
            report, path = agent.run(q, verbose=not args.quiet)
            print(f"{report['symbol']}: {report['verdict']} {report['score']}/100 -> {path}")
        except AgentError as exc:
            print(f"{q}: ERROR — {exc}", file=sys.stderr)
            failed += 1
        except Exception as exc:  # keep the batch going; report the failure
            print(f"{q}: ERROR — {type(exc).__name__}: {exc}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
