#!/usr/bin/env python3
"""
scripts/scan_symbols.py — Catálogo inteligente de pares (standalone).

Uso: python scripts/scan_symbols.py [--top 10]
"""
from __future__ import annotations

import asyncio
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)

from dotenv import load_dotenv  # noqa: E402

from core.deriv_client import DerivClient  # noqa: E402
from core.rest_api import DerivREST  # noqa: E402
from core.scanner import format_table, scan_symbols  # noqa: E402


async def main() -> int:
    top = 10
    ticks = 200
    if "--top" in sys.argv:
        top = int(sys.argv[sys.argv.index("--top") + 1])
    if "--ticks" in sys.argv:
        ticks = int(sys.argv[sys.argv.index("--ticks") + 1])

    load_dotenv(os.path.join(BASE_DIR, "config", ".env"))
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    demo = rest.get_demo_account()
    client = DerivClient(ws_url=rest.get_demo_ws_url(demo["account_id"]))
    await client.connect()
    try:
        print(f"\n  🔍 CATÁLOGO INTELIGENTE · a analisar pares/índices "
              f"(payouts reais + {ticks} dígitos cada)...\n")
        rows = await scan_symbols(client, ticks=ticks)
        print(format_table(rows, top=top))
        eligible = [r for r in rows if r.get("ok")]
        if eligible:
            b = eligible[0]
            print(f"\n  🏆 MELHOR PAR: {b['symbol']}  (score {b['score']:+.4f} | "
                  f"payout motor {b['motor_ratio']:.3f} · escudo {b['escudo_ratio']:.3f})")
        else:
            print("\n  ⚠️ Nenhum par passa os gates do Payout Sniper — manter R_100.")
        print(f"\n  ℹ️  Todos os dígitos têm EV negativo por design — o catálogo "
              f"escolhe o MENOS NEGATIVO. Desvios curtos são ruído.")
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
