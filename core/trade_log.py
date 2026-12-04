"""
core/trade_log.py — registo de trades em CSV POR DIA (logs/trades_YYYY-MM-DD.csv).

Substitui o antigo logs/trades.csv acumulativo: cada dia tem o seu ficheiro,
logo os relatórios e auditorias não misturam sessões/dias.
O ficheiro antigo logs/trades.csv mantém-se como arquivo histórico.
"""
from __future__ import annotations

import csv
import os
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOGS_DIR = os.path.join(BASE_DIR, "logs")


def trades_log_path(day: str | None = None) -> str:
    """Caminho do CSV do dia. `day` = 'YYYY-MM-DD' (ou ISO — usa os 10 primeiros)."""
    d = (day or "")[:10] or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return os.path.join(LOGS_DIR, f"trades_{d}.csv")


def log_trade(row: dict) -> None:
    """Acrescenta uma linha ao CSV do dia (cabeçalho na primeira linha do ficheiro)."""
    path = trades_log_path(str(row.get("timestamp", "")))
    os.makedirs(LOGS_DIR, exist_ok=True)
    new = not os.path.exists(path)
    with open(path, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(list(row.keys()))
        w.writerow(list(row.values()))
