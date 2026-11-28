"""
ETAPA 6 — Simulação: impacto de N trades/dia no Protocolo B+.

Modelo: cada trade = DIGITDIFF stake 1.00 (win +0.09 com p=0.9; lose -1.00).
Variantes: stop-loss diário (para após atingir), stop-win diário (para ao atingir).

Métricas: P(dia verde), mediana, P5, P95, P(mês verde = 22 dias), trades/dia.

Uso: .venv/bin/python scripts/optimize_trades_per_day.py
"""
from __future__ import annotations

import random

WIN_P, WIN_G = 0.90, 0.09
N_DAYS, N_MONTHS_DAYS = 50000, 22


def sim_day(rng, n_trades, sl, tw):
    pnl, done = 0.0, 0
    for _ in range(n_trades):
        if rng.random() < WIN_P:
            pnl += WIN_G
        else:
            pnl -= 1.0
        done += 1
        if sl is not None and pnl <= -sl:
            break
        if tw is not None and pnl >= tw:
            break
    return pnl, done


def sim_month(rng, n_trades, sl, tw):
    return sum(sim_day(rng, n_trades, sl, tw)[0] for _ in range(N_MONTHS_DAYS))


def main():
    configs = [
        ("1 trade/dia (atual)",            1, None, None),
        ("2 trades/dia",                   2, None, None),
        ("2 trades + SL 2",                2, 2.0, None),
        ("2 trades + SL 2 + TW 0.5",       2, 2.0, 0.5),
        ("3 trades/dia",                   3, None, None),
        ("3 trades + SL 2",                3, 2.0, None),
        ("3 trades + SL 2 + TW 0.5",       3, 2.0, 0.5),
        ("5 trades/dia",                   5, None, None),
        ("5 trades + SL 3",                5, 3.0, None),
        ("5 trades + SL 3 + TW 0.5",       5, 3.0, 0.5),
        ("5 trades + SL 3 + TW 1.0",       5, 3.0, 1.0),
    ]

    print(f"  ETAPA 6 — N trades/dia ({N_DAYS} dias simulados por config; "
          f"mês = {N_MONTHS_DAYS} dias)\n")
    print(f"  {'Configuração':<28}{'P(dia verde)':<14}{'Mediana':<9}{'P5':<8}"
          f"{'P95':<8}{'P(mês verde)':<14}{'Trades/dia':<11}")
    print(f"  {'-'*27} {'-'*13} {'-'*8} {'-'*7} {'-'*7} {'-'*13} {'-'*10}")

    for name, n, sl, tw in configs:
        rng = random.Random(2026)
        days = [sim_day(rng, n, sl, tw) for _ in range(N_DAYS)]
        pnls = sorted(p for p, _ in days)
        trades = sum(t for _, t in days) / N_DAYS
        nd = len(pnls)
        p_green = sum(1 for p in pnls if p > 0) / nd
        # mês
        rng2 = random.Random(2026)
        months = [sim_month(rng2, n, sl, tw) for _ in range(2000)]
        p_month = sum(1 for m in months if m > 0) / len(months)
        print(f"  {name:<28}{p_green:>11.1%}   {pnls[nd//2]:>+7.2f}  "
              f"{pnls[int(nd*0.05)]:>+6.2f}  {pnls[int(nd*0.95)]:>+6.2f}  "
              f"{p_month:>11.1%}   {trades:>8.1f}")

    print("""
  ==============================================================
  LEITURA:
  - P(dia verde) cai com mais trades (margem -1.9%/trade acumula)
  - P(mês verde) mantém-se ~1/3 (a margem estrutural domina longos
    períodos em QUALQUER configuração)
  - Stops diários limitam a cauda (P5) mas cortam ganhos de bons dias
  - Ganho absoluto por dia bom cresce com N (mais trades = mais +0.09)
  ==============================================================""")


if __name__ == "__main__":
    main()
