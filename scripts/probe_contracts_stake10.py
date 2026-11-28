"""
Sonda: payouts REAIS a stake 10.00 para os contratos das novas estratégias.
Guarda data/payouts_stake10.json para os backtests.
"""
import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
from core.rest_api import DerivREST
from core.deriv_client import DerivClient

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE, "config", ".env"))

TARGETS = [
    ("DIGITDIFF", "5"),      # referência (estratégia atual)
    ("DIGITEVEN", None),
    ("DIGITODD", None),
    ("DIGITOVER", "1"),
    ("DIGITUNDER", "8"),     # espelho de Over 1
    ("DIGITOVER", "2"),
    ("DIGITUNDER", "7"),
    ("DIGITOVER", "3"),
    ("DIGITUNDER", "6"),
]


async def main():
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    demo = rest.get_demo_account()
    ws = rest.get_demo_ws_url(demo["account_id"])
    c = DerivClient(ws_url=ws)
    out = {}
    await c.connect()
    try:
        print(f"  {'Contrato':<13}{'B':<4}{'Ask':<9}{'Payout':<10}{'Rácio':<9}{'Lucro/win':<11}")
        for ct, b in TARGETS:
            try:
                r = await c.proposal(ct, 10.0, "R_100", barrier=b, basis="stake")
                p = r["proposal"]
                ask, po = float(p["ask_price"]), float(p["payout"])
                out[f"{ct}|{b or '-'}"] = {"ask": ask, "payout": po}
                print(f"  {ct:<13}{b or '-':<4}{ask:<9.2f}{po:<10.2f}{po/ask:<9.4f}"
                      f"{po-ask:>+9.2f}")
            except Exception as e:
                print(f"  {ct:<13}{b or '-':<4}ERRO: {str(e)[:50]}")
    finally:
        await c.close()
    path = os.path.join(BASE, "data", "payouts_stake10.json")
    with open(path, "w") as f:
        json.dump(out, f, indent=2)
    print(f"\n  💾 data/payouts_stake10.json")

asyncio.run(main())
