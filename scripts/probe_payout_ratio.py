"""
Sonda rápida: rácio payout/ask do DIGITDIFF por stake e basis.
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from dotenv import load_dotenv
from core.rest_api import DerivREST
from core.deriv_client import DerivClient

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(BASE, "config", ".env"))


async def main():
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    demo = rest.get_demo_account()
    ws = rest.get_demo_ws_url(demo["account_id"])
    c = DerivClient(ws_url=ws)
    await c.connect()
    try:
        print("  BASIS=stake:")
        for s in [1.0, 2.0, 5.0, 9.43, 10.0, 20.0, 50.0]:
            r = await c.proposal("DIGITDIFF", s, "R_100", barrier="5", basis="stake")
            p = r["proposal"]
            ask, po = float(p["ask_price"]), float(p["payout"])
            print(f"    stake {s:>6.2f} -> ask {ask:>7.2f} payout {po:>8.2f} "
                  f"rácio {po/ask:.4f}  EV {100*(0.9*po/ask-1):+.2f}%")
        print("  BASIS=payout:")
        for po_want in [1.09, 2.18, 5.45, 10.90, 21.80, 54.50]:
            r = await c.proposal("DIGITDIFF", po_want, "R_100", barrier="5", basis="payout")
            p = r["proposal"]
            ask, po = float(p["ask_price"]), float(p["payout"])
            print(f"    payout pedido {po_want:>6.2f} -> ask {ask:>7.2f} payout {po:>8.2f} "
                  f"rácio {po/ask:.4f}  EV {100*(0.9*po/ask-1):+.2f}%")
    finally:
        await c.close()

asyncio.run(main())
