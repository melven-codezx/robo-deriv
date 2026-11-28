"""
ETAPA 4 (fase 1) — Recolha de dados reais do mercado de Dígitos.

Usa o WebSocket PÚBLICO (sem conta) para recolher ticks históricos de
vários Índices de Volatilidade e extrair o último dígito de cada tick.

Saída: data/ticks_<SIMBOLO>.csv  (colunas: idx,epoch,quote,digit)

Uso: .venv/bin/python scripts/collect_digit_data.py
"""
from __future__ import annotations

import asyncio
import csv
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.deriv_client import DerivClient, last_digit_from_quote, last_digit_precise  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")

# símbolo -> nº de ticks a recolher (máx. API por chamada: 5000)
TARGETS = {
    "R_100": 5000,
    "R_10": 1000,
    "R_25": 1000,
    "R_50": 1000,
    "R_75": 1000,
}


async def collect(symbol: str, count: int) -> str:
    client = DerivClient()
    await client.connect()
    try:
        resp = await client.ticks_history(symbol, count=count)
        hist = resp.get("history", {})
        prices = hist.get("prices", [])
        times = hist.get("times", [])
        pip_size = int(float(resp.get("pip_size", 2)))
        rows = []
        for i, (t, q) in enumerate(zip(times, prices)):
            try:
                d = last_digit_precise(q, pip_size)
            except Exception:
                d = last_digit_from_quote(q)
            rows.append((i, t, q, d))
        path = os.path.join(DATA_DIR, f"ticks_{symbol}.csv")
        with open(path, "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["idx", "epoch", "quote", "digit"])
            w.writerows(rows)
        return f"{symbol}: {len(rows)} ticks (pip_size={pip_size}) -> {os.path.basename(path)}"
    finally:
        await client.close()


async def main() -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    print("  ETAPA 4 — Recolha de dados do mercado de Dígitos (WS público)\n")
    for symbol, count in TARGETS.items():
        try:
            msg = await collect(symbol, count)
            print(f"  ✅ {msg}")
        except Exception as e:
            print(f"  ❌ {symbol}: {e}")
    print("\n  💾 Dados guardados em data/ticks_*.csv")


if __name__ == "__main__":
    asyncio.run(main())
