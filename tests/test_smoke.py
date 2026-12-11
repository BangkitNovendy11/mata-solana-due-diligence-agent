"""Smoke test: run MATA end-to-end on one real token and check the memo.

Requires network (live CoinGecko API + Solana RPC). Run:
    python3 -m pytest tests/test_smoke.py -v
or:
    python3 tests/test_smoke.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from mata.agent import MataAgent  # noqa: E402


def test_bonk_memo(tmp_path):
    agent = MataAgent(out_dir=str(tmp_path))
    report, memo_path = agent.run("BONK", verbose=False)
    assert os.path.exists(memo_path)
    with open(memo_path) as f:
        memo = f.read()
    assert "Verdict" in memo
    assert "CoinGecko" in memo
    assert "Solscan" in memo
    assert report["symbol"] == "BONK"
    assert report["score"] >= 0 and report["score"] <= 100
    assert report["verdict"] in ("PASS", "CAUTION", "AVOID")
    assert report["coingecko"] is not None  # live market data was fetched
    print(f"OK: BONK {report['verdict']} {report['score']}/100 -> {memo_path}")


if __name__ == "__main__":
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        test_bonk_memo(d)
