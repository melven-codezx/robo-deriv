#!/usr/bin/env python3
"""Escada DIGITMATCH de aterragem exata — 12.00 -> 15.00 (2026-12-03).

Estrutura "bold ladder" (ótima em jogos subfair — Dubins & Savage):
  · cada bilhete DIGITMATCH: s = (15.00 - banca)/(ratio - 1)  → win = 15.00 EXATO
  · cada derrota cresce a fenda ~12,6%; ruína com ~13 derrotas seguidas
  · simulação 200k: 74,7% de sucesso (rácio ao vivo 8.943)
Demo only. Para em: banca >= 15.00 (SUCESSO) ou < 0.35 (FIM).
"""
import asyncio
import os
import sys
from collections import Counter
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, "config", ".env"))

from core.rest_api import DerivREST
from core.deriv_client import DerivClient, DerivAPIError

import argparse
_argv = argparse.ArgumentParser(description="Escada DIGITMATCH bold (aterrogem exata)")
_argv.add_argument("--target", type=float, default=15.00, help="alvo de banca")
TARGET = _argv.parse_args().target
MIN_STAKE = 0.35
SYMBOL = "R_25"


class Retry:
    def __init__(self, c):
        self.c = c

    async def send(self, *a, **k):
        for i in range(8):
            try:
                return await self.c.send(*a, **k)
            except (DerivAPIError, OSError, EOFError, asyncio.TimeoutError) as e:
                if any(x in str(e) for x in ("RateLimit", "Timeout")) or isinstance(
                    e, (OSError, EOFError, asyncio.TimeoutError)
                ):
                    print(f"    ⏳ retry em {5 * (i + 1)}s ({str(e)[:40]})")
                    await asyncio.sleep(5 * (i + 1))
                    continue
                raise
        raise RuntimeError("limite de retries")


def log(msg):
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


async def hot_digit(rest: Retry) -> int:
    r = await rest.send({"ticks_history": SYMBOL, "count": 25, "end": "latest",
                         "style": "ticks"})
    prices = r.get("history", {}).get("prices", [])
    digits = [str(p)[-1] for p in prices if str(p)[-1].isdigit()]
    return int(Counter(digits).most_common(1)[0][0])


async def get_balance(rest: Retry) -> float:
    r = await rest.send({"balance": 1})
    return float(r.get("balance", {}).get("balance", 0))


async def match_ticket(rest: Retry, digit: int, stake: float):
    """Compra 1 bilhete DIGITMATCH e espera o assentamento. -> (profit, ratio)."""
    q = await rest.send({"proposal": 1, "amount": stake, "basis": "stake",
                         "contract_type": "DIGITMATCH", "currency": "USD",
                         "duration": 1, "duration_unit": "t",
                         "underlying_symbol": SYMBOL, "barrier": str(digit)})
    p = q.get("proposal", {})
    pid, ask = p.get("id"), float(p.get("ask_price", 0) or 0)
    payout = float(p.get("payout", 0) or 0)
    ratio = payout / ask if ask else 8.94
    b = await rest.send({"buy": pid, "price": ask})
    cid = b.get("buy", {}).get("contract_id")
    for _ in range(150):
        poc = await rest.send({"proposal_open_contract": 1, "contract_id": cid})
        c = poc.get("proposal_open_contract", {})
        if c.get("is_sold"):
            return float(c.get("profit", 0) or 0), ratio
        await asyncio.sleep(2)
    raise RuntimeError("settle não concluiu")


async def main() -> int:
    api = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    d = api.get_demo_account()
    if str(d.get("loginid") or d.get("account_id", "")).upper().startswith("CR"):
        raise SystemExit("🚨 conta REAL — BLOQUEADO")
    log(f"🎯 ESCADA DIGITMATCH | {TARGET:.2f} alvo | conta DEMO {d['account_id']}")
    c = DerivClient(ws_url=api.get_demo_ws_url(d["account_id"]))
    await c.connect()
    rest = Retry(c)
    n = 0
    try:
        while True:
            bank = await get_balance(rest)
            gap = round(TARGET - bank, 2)
            if gap <= 0:
                log(f"🏁🏆 SUCESSO — banca {bank:.2f} >= {TARGET:.2f} em {n} bilhetes")
                return 0
            if bank < MIN_STAKE:
                log(f"🏁 FIM — banca {bank:.2f} < mínimo operacional ({n} bilhetes)")
                return 0
            n += 1
            digit = await hot_digit(rest)
            # ratio ao vivo (sondagem curta) e stake bold de aterragem exata
            q = await rest.send({"proposal": 1, "amount": MIN_STAKE, "basis": "stake",
                                 "contract_type": "DIGITMATCH", "currency": "USD",
                                 "duration": 1, "duration_unit": "t",
                                 "underlying_symbol": SYMBOL, "barrier": str(digit)})
            p = q.get("proposal", {})
            ratio = (float(p.get("payout", 0) or 0) /
                     float(p.get("ask_price", 1) or 1)) or 8.94
            stake = round(gap / (ratio - 1), 2)
            if stake < MIN_STAKE:
                stake = round(min(bank, MIN_STAKE), 2)
            if stake > bank:
                stake = round(bank, 2)
            log(f"🎫 bilhete {n} — dígito {digit} · stake {stake:.2f} bold "
                f"(fenda {gap:.2f} · rácio {ratio:.3f} → aterragem {TARGET:.2f})")
            profit, _ = await match_ticket(rest, digit, stake)
            bank = await get_balance(rest)
            log(f"   {'🟢 GANHOU' if profit > 0 else '🔴 PERDEU'} {profit:+.2f} "
                f"| banca {bank:.2f}")
    finally:
        await c.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
