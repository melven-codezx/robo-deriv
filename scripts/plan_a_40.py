#!/usr/bin/env python3
"""PLANO A — 2.03 -> 40.00 USD (2026-12-03).

1) Bilhete DIGITMATCH ALL-IN (2.03) — 10% de ir a ~17.93
2) Se ganhar: remate BOLD no motor OverOne (DIGITOVER 1): cada stake calculado
   para aterrar EXATAMENTE em 40.00 (s = (40 - banca)/(ratio - 1), bold = min(banca, s))
3) Fim: banca >= 40.00 (SUCESSO) ou banca < 0.35 (FIM). Demo only.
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

TARGET = 40.00
ALL_IN = 2.03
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
                msg = str(e)
                if any(k in msg for k in ("RateLimit", "Timeout")) or isinstance(
                    e, (OSError, EOFError, asyncio.TimeoutError)
                ):
                    print(f"    ⏳ retry ({msg[:40]}) em {5 * (i + 1)}s")
                    await asyncio.sleep(5 * (i + 1))
                    continue
                raise
        raise RuntimeError("limite de retries")


def log(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


async def hot_digit(rest: Retry) -> int:
    r = await rest.send({"ticks_history": SYMBOL, "count": 25, "end": "latest",
                         "style": "ticks"})
    prices = r.get("history", {}).get("prices", [])
    digits = [str(p)[-1] for p in prices if str(p)[-1].isdigit()]
    return int(Counter(digits).most_common(1)[0][0])


async def quote(rest: Retry, ctype: str, barrier, probe: float):
    # NOTA API nova: underlying_symbol + barrier string + amount numérico
    r = await rest.send({"proposal": 1, "amount": probe, "basis": "stake",
                         "contract_type": ctype, "currency": "USD",
                         "duration": 1, "duration_unit": "t",
                         "underlying_symbol": SYMBOL, "barrier": str(barrier)})
    p = r.get("proposal", {})
    return (p.get("id"), float(p.get("ask_price", 0) or 0),
            float(p.get("payout", 0) or 0))


async def buy_settle(rest: Retry, pid, ask) -> float:
    b = await rest.send({"buy": pid, "price": ask})
    cid = b.get("buy", {}).get("contract_id")
    for _ in range(150):
        poc = await rest.send({"proposal_open_contract": 1, "contract_id": cid})
        c = poc.get("proposal_open_contract", {})
        if c.get("is_sold"):
            return float(c.get("profit", 0) or 0), cid
        await asyncio.sleep(2)
    raise RuntimeError("settle não concluiu")


async def get_balance(rest: Retry) -> float:
    r = await rest.send({"balance": 1})
    return float(r.get("balance", {}).get("balance", 0))


async def main() -> int:
    rest_api = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    d = rest_api.get_demo_account()
    if str(d.get("loginid") or d.get("account_id", "")).upper().startswith("CR"):
        raise SystemExit("🚨 conta REAL — BLOQUEADO")
    log(f"🎯 PLANO A | conta DEMO {d['account_id']} | {ALL_IN:.2f} -> {TARGET:.2f}")
    c = DerivClient(ws_url=rest_api.get_demo_ws_url(d["account_id"]))
    await c.connect()
    rest = Retry(c)
    try:
        bank = await get_balance(rest)
        log(f"💰 banca inicial: {bank:.2f}")

        # ---- PASSO 1: bilhete DIGITMATCH ALL-IN ----
        if bank < MIN_STAKE:
            log("🛑 banca insuficiente para começar"); return 1
        dig = await hot_digit(rest)
        stake = round(min(bank, ALL_IN), 2)
        pid, ask, payout = await quote(rest, "DIGITMATCH", dig, stake)
        log(f"🎫 PASSO 1 — DIGITMATCH dígito {dig} · stake {stake:.2f} · "
            f"payout {payout:.2f} ({payout / ask if ask else 0:.2f}x)")
        profit, cid = await buy_settle(rest, pid, ask)
        bank = await get_balance(rest)
        log(f"   {'🟢 GANHOU' if profit > 0 else '🔴 PERDEU'} {profit:+.2f} | banca {bank:.2f}")

        if profit <= 0 or bank < MIN_STAKE:
            log(f"🏁 PLANO A TERMINADO — bilhete perdido · banca final {bank:.2f}")
            return 0

        # ---- PASSO 2: remate BOLD no motor ----
        n = 0
        while bank < TARGET:
            if bank < MIN_STAKE:
                log(f"🏁 PLANO A TERMINADO — banca {bank:.2f}"); return 0
            n += 1
            pid1, ask1, pay1 = await quote(rest, "DIGITOVER", 1, MIN_STAKE)
            ratio = pay1 / ask1 if ask1 else 1.23
            need = round((TARGET - bank) / (ratio - 1), 2)
            stake = round(min(bank, need), 2)
            if stake < MIN_STAKE:
                stake = round(min(bank, MIN_STAKE), 2)
            pid2, ask2, pay2 = await quote(rest, "DIGITOVER", 1, stake)
            log(f"⚔️ PASSO 2 #{n} — DIGITOVER 1 · stake {stake:.2f} bold "
                f"(alvo exato {TARGET:.2f}) · rácio {ratio:.3f}")
            profit, cid = await buy_settle(rest, pid2, ask2)
            bank = await get_balance(rest)
            log(f"   {'🟢' if profit > 0 else '🔴'} {profit:+.2f} | banca {bank:.2f}")

        log(f"🏁🏆 PLANO A CONCLUÍDO — BANCA {bank:.2f} >= {TARGET:.2f} em {n} remates")
        return 0
    finally:
        await c.close()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
