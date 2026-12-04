#!/usr/bin/env python3
"""Mistura bold: escada DIGITMATCH até SWITCH e motor bold até TARGET (2026-12-03).

Simulação 200k para 30->60: MIX MATCH->MOTOR(>=50) 45,7% > MATCH puro 45,2%
> MOTOR 36,6% > DIFF 26,3%.  Aterragem exata em ambos os estágios:
  s = (alvo - banca)/(ratio - 1), bold = min(banca, s).
Demo only. Para em: banca >= TARGET (SUCESSO) ou < 0.35 (FIM).
"""
import argparse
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

_argv = argparse.ArgumentParser(description="MIX bold: MATCH ladder + motor finish")
_argv.add_argument("--target", type=float, default=60.00)
_argv.add_argument("--switch", type=float, default=50.00,
                   help="acima deste valor passa a motor bold")
TARGET = _argv.parse_args().target
SWITCH = _argv.parse_args().switch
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


async def trade(rest: Retry, ctype: str, barrier, stake: float):
    """Compra 1 contrato e espera assentamento. -> (profit, ratio)."""
    q = await rest.send({"proposal": 1, "amount": stake, "basis": "stake",
                         "contract_type": ctype, "currency": "USD",
                         "duration": 1, "duration_unit": "t",
                         "underlying_symbol": SYMBOL, "barrier": str(barrier)})
    p = q.get("proposal", {})
    ask = float(p.get("ask_price", 0) or 0)
    payout = float(p.get("payout", 0) or 0)
    ratio = payout / ask if ask else 8.94
    b = await rest.send({"buy": p.get("id"), "price": ask})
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
    log(f"🎯 MIX BOLD | MATCH até {SWITCH:.2f} -> MOTOR até {TARGET:.2f} "
        f"| conta DEMO {d['account_id']}")
    c = DerivClient(ws_url=api.get_demo_ws_url(d["account_id"]))
    await c.connect()
    rest = Retry(c)
    n = 0
    try:
        while True:
            bank = await get_balance(rest)
            gap = round(TARGET - bank, 2)
            if gap <= 0:
                log(f"🏁🏆 SUCESSO — banca {bank:.2f} >= {TARGET:.2f} em {n} trades")
                return 0
            if bank < MIN_STAKE:
                log(f"🏁 FIM — banca {bank:.2f} < mínimo ({n} trades)")
                return 0
            n += 1
            if bank >= SWITCH:
                # --- estágio 2: motor bold de aterragem exata ---
                ctype, barrier = "DIGITOVER", 1
                q = await rest.send({"proposal": 1, "amount": MIN_STAKE,
                                     "basis": "stake", "contract_type": ctype,
                                     "currency": "USD", "duration": 1,
                                     "duration_unit": "t",
                                     "underlying_symbol": SYMBOL,
                                     "barrier": str(barrier)})
                p = q.get("proposal", {})
                ratio = (float(p.get("payout", 0) or 0) /
                         float(p.get("ask_price", 1) or 1)) or 1.171
            else:
                # --- estágio 1: bilhete MATCH bold de aterragem exata ---
                ctype, barrier = "DIGITMATCH", await hot_digit(rest)
                q = await rest.send({"proposal": 1, "amount": MIN_STAKE,
                                     "basis": "stake", "contract_type": ctype,
                                     "currency": "USD", "duration": 1,
                                     "duration_unit": "t",
                                     "underlying_symbol": SYMBOL,
                                     "barrier": str(barrier)})
                p = q.get("proposal", {})
                ratio = (float(p.get("payout", 0) or 0) /
                         float(p.get("ask_price", 1) or 1)) or 8.94
            stake = round(gap / (ratio - 1), 2)
            if stake < MIN_STAKE:
                stake = round(min(bank, MIN_STAKE), 2)
            if stake > bank:
                stake = round(bank, 2)
            log(f"{'⚔️ MOTOR' if bank >= SWITCH else '🎫 MATCH'} trade {n} — "
                f"barreira {barrier} · stake {stake:.2f} bold "
                f"(fenda {gap:.2f} · rácio {ratio:.3f} → {TARGET:.2f})")
            profit, _ = await trade(rest, ctype, barrier, stake)
            bank = await get_balance(rest)
            log(f"   {'🟢 GANHOU' if profit > 0 else '🔴 PERDEU'} {profit:+.2f} "
                f"| banca {bank:.2f}")
    finally:
        await c.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
