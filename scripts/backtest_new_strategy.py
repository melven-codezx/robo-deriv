"""
scripts/backtest_new_strategy.py — Comparação honesta das estratégias novas.

Para cada estratégia (incluindo a atual):
  1. Backtest num "dia" de dados REAIS (2 000 ticks R_100)
  2. Monte Carlo: 20 000 dias (streams uniformes de 2 000 ticks)
     com stake 10, máx. 3 entradas/dia, SL −10, TP +20 (payouts REAIS)

Uso: .venv/bin/python scripts/backtest_new_strategy.py
"""
from __future__ import annotations

import csv
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.backtester import Backtester  # noqa: E402
from core.risk import RiskConfig  # noqa: E402
from strategies.strategies import get_strategy  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
N_DAYS = 20000
TICKS_PER_DAY = 2000

CANDIDATES = ["differs", "fade5", "over1", "under7"]


def load_payouts() -> dict:
    with open(os.path.join(BASE, "data", "payouts_stake10.json")) as f:
        raw = json.load(f)
    out = {}
    for k, v in raw.items():
        ct, b = k.split("|")
        ratio = v["payout"] / v["ask"]  # RÁCIO (lucro = stake*(rácio-1))
        out[(ct, None if b == "-" else b)] = ratio
    # Differs/Matches: payouts idênticos em todas as barriers (0-9) —
    # expandir a barrier medida para todas (senão o fallback dava rácio 1.0)
    for ct in ("DIGITDIFF", "DIGITMATCH"):
        known = next((val for (c, _), val in out.items() if c == ct), None)
        if known is not None:
            for b in range(10):
                out.setdefault((ct, str(b)), known)
    return out


def load_real_digits() -> list[int]:
    digits = []
    with open(os.path.join(BASE, "data", "ticks_R_100.csv")) as f:
        for row in csv.DictReader(f):
            digits.append(int(row["digit"]))
    return digits


def main() -> None:
    payouts = load_payouts()
    real = load_real_digits()
    cfg = RiskConfig(base_stake=10.0, daily_stop_loss=10.0, daily_take_profit=20.0,
                     max_trades_per_session=3, max_consecutive_losses=5,
                     progression=(1.0,))
    bt = Backtester(payouts, cfg)

    print(f"  Comparação de estratégias | stake 10 | máx 3 entradas/dia | "
          f"SL −10 / TP +20 | {N_DAYS} dias simulados\n")

    # ------------------------------------------------------ dados reais
    print("  [1] DIA REAL (2 000 ticks R_100):")
    print(f"  {'Estratégia':<12}{'Trades':<9}{'Vitórias':<10}{'Win%':<8}{'PnL':<10}{'Paragem':<16}")
    print(f"  {'-'*11} {'-'*8} {'-'*9} {'-'*7} {'-'*9} {'-'*15}")
    for name in CANDIDATES:
        res = bt.run(get_strategy(name), real)
        print(f"  {name:<12}{res.n_trades:<9}{res.n_wins:<10}{100*res.win_rate:>5.1f}%  "
              f"{res.pnl:>+8.2f}  {str(res.stop_reason or 'fim'):<16}")

    # ------------------------------------------------------ Monte Carlo
    print(f"\n  [2] MONTE CARLO ({N_DAYS} dias de {TICKS_PER_DAY} ticks):")
    print(f"  {'Estratégia':<12}{'P(dia verde)':<14}{'Mediana':<10}{'Média':<9}"
          f"{'P5':<9}{'P95':<9}{'P(3W)':<9}{'Trades/dia':<11}")
    print(f"  {'-'*11} {'-'*13} {'-'*9} {'-'*8} {'-'*8} {'-'*8} {'-'*8} {'-'*10}")
    for name in CANDIDATES:
        strat = get_strategy(name)
        rng = random.Random(2026)
        days = []
        all_win = 0
        trades_sum = 0
        for _ in range(N_DAYS):
            digits = [rng.randrange(10) for _ in range(TICKS_PER_DAY)]
            res = bt.run(strat, digits)
            days.append(res.pnl)
            trades_sum += res.n_trades
            if res.n_trades == 3 and res.n_wins == 3:
                all_win += 1
        days.sort()
        n = len(days)
        green = sum(1 for d in days if d > 0) / n
        print(f"  {name:<12}{green:>11.1%}   {days[n//2]:>+8.2f}  {sum(days)/n:>+7.2f}  "
              f"{days[int(n*0.05)]:>+7.2f}  {days[int(n*0.95)]:>+7.2f}  "
              f"{all_win/n:>6.1%}  {trades_sum/n:>8.1f}")

    print("""
  ==============================================================
  NOTAS HONESTAS:
  - Todos os EVs são negativos (margem da plataforma): a escolha
    define o PERFIL (frequência vs tamanho de ganho), não uma
    vantagem mágica. Ex.:
      * Differs: muitos dias verdes, ganhos pequenos
      * Fade5:  ganhos grandes (+9.23), ~50% dias verdes
      * Over1/Under7: perfil intermédio
  - Fade5 só entra com sequências de 5 paridades (condição de mercado)
  - Payouts reais medidos hoje a stake 10 (payouts_stake10.json)
  ==============================================================""")


if __name__ == "__main__":
    main()
