"""Solana RPC client (read-only). No keys, no transactions, no wallet.

Primary RPC: api.mainnet-beta.solana.com (needs a non-browser User-Agent).
Fallback for getAccountInfo: solana-rpc.publicnode.com.
"""
import os

import requests

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
FALLBACK_RPC = "https://solana-rpc.publicnode.com"
USER_AGENT = "mata-agent/1.0"


class SolanaError(Exception):
    pass


class SolanaClient:
    def __init__(self, rpc_url=None, timeout=25):
        self.rpc_url = rpc_url or os.environ.get(
            "SOLANA_RPC_URL", DEFAULT_RPC
        )
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update(
            {"Content-Type": "application/json", "User-Agent": USER_AGENT}
        )

    def _call(self, url, method, params):
        resp = self.session.post(
            url,
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            timeout=self.timeout,
        )
        data = resp.json()
        if "error" in data:
            raise SolanaError(f"{method}: {data['error']}")
        return data.get("result")

    def _call_with_fallback(self, method, params):
        try:
            return self._call(self.rpc_url, method, params)
        except Exception:
            if method == "getAccountInfo":
                return self._call(FALLBACK_RPC, method, params)
            raise

    def mint_info(self, mint):
        """Parsed mint account: decimals, mint/freeze authority, supply.

        Returns dict with keys: decimals, mint_authority (None = renounced),
        freeze_authority (None = no freeze), is_initialized, slot.
        Returns None if the address is not a token mint.
        """
        result = self._call_with_fallback(
            "getAccountInfo", [mint, {"encoding": "jsonParsed"}]
        )
        if not result or not result.get("value"):
            return None
        data = result["value"]["data"]
        if isinstance(data, str) or data.get("program") != "spl-token":
            return None
        info = data["parsed"]["info"]
        return {
            "decimals": info.get("decimals"),
            "mint_authority": info.get("mintAuthority"),
            "freeze_authority": info.get("freezeAuthority"),
            "is_initialized": info.get("isInitialized"),
            "slot": result.get("context", {}).get("slot"),
        }

    def token_supply(self, mint):
        """On-chain total supply (uiAmount) or None."""
        result = self._call(self.rpc_url, "getTokenSupply", [mint])
        if not result or not result.get("value"):
            return None
        return result["value"].get("uiAmount")

    def largest_holders(self, mint, top_n=10):
        """Top holders by balance. Returns (list, total_pct) or (None, None).

        getTokenLargestAccounts is rate-limited on public RPCs; returns
        (None, None) instead of failing the whole run when unavailable.
        """
        try:
            result = self._call(
                self.rpc_url, "getTokenLargestAccounts", [mint]
            )
        except Exception:
            return None, None
        if not result or not result.get("value"):
            return None, None
        accounts = result["value"][:top_n]
        supply = self.token_supply(mint)
        total_pct = None
        if supply:
            total = sum(float(a.get("uiAmount") or 0) for a in accounts)
            total_pct = total / supply * 100
        holders = [
            {
                "address": a.get("address"),
                "ui_amount": a.get("uiAmount"),
                "pct": (float(a.get("uiAmount") or 0) / supply * 100)
                if supply
                else None,
            }
            for a in accounts
        ]
        return holders, total_pct
