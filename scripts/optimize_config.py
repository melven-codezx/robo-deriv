"""
ETAPA 4.4 — Otimização de grid da configuração de sessão (DiffersGrinder).

Varia: TP (take-profit), SL (stop-loss), máx. trades/sessão, progressão de stake.
Objetivo: maximizar P(lucro/sessão) com mediana positiva e perda máxima limitada.

Simulador rápido dedicado (dígitos uniformes, payouts reais: +9% / −100%).

Uso: .venv/bin/python scripts/optimize_config.py
"""
from __future__ import annotations

import random
import sys
from itertools import product

WIN_PROB = 0.90          # DIGITDIFF
WIN_GAIN = 0.09          # +9% do stake (payout 1.09)
PROGRESSIONS = {
    "fixo": (1.0,),
    "moderado": (1.0, 1.0, 2.0, 2.0, 3.0),
}

N_SESSIONS = 4000
MAX_TICKS = 400


def simulate(tp, sl, max_trades, progression, n_sessions=N_SESSIONS, seed=1):
    rng = random.Random(seed)
    prog = PROGRESSIONS[progression]
    pnls = []
    wins_sessions = 0
    reasons = {"TP": 0, "SL": 0, "PAUSA": 0, "FIM": 0}
    for _ in range(n_sessions):
        pnl = 0.0
        step = 0
        consec = 0
        trades = 0
        reason = "FIM"
        while trades < max_trades and trades < MAX_TICKS:
            stake_mult = min(prog[min(step, len(prog) - 1)], 3.0)
            stake = stake_mult
            if rng.random() < WIN_PROB:
                pnl += stake * WIN_GAIN
                step = 0
                consec = 0
            else:
                pnl -= stake
                step = min(step + 1, len(prog) - 1)
                consec += 1
            trades += 1
            if pnl >= tp:
                reason = "TP"
                break
            if pnl <= -sl:
                reason = "SL"
                break
            if consec >= 5:
                reason = "PAUSA"
                break
        reasons[reason] += 1
        pnls.append(pnl)
        if pnl > 0:
            wins_sessions += 1
    pnls.sort()
    n = len(pnls)
    return {
        "p_lucro": wins_sessions / n,
        "mean": sum(pnls) / n,
        "median": pnls[n // 2],
        "p5": pnls[int(n * 0.05)],
        "p95": pnls[int(n * 0.95)],
        "p_tp": reasons["TP"] / n,
        "p_sl": reasons["SL"] / n,
    }


def main() -> None:
    print("  ETAPA 4.4 — Grid search DiffersGrinder "
          f"({N_SESSIONS} sessões/combo, máx {MAX_TICKS} ticks)\n")
    tps = [1, 2, 3, 5, 8]
    sls = [3, 5, 10, 20]
    maxs = [10, 20, 50, 100]
    rows = []
    for tp, sl, mt, prog in product(tps, sls, maxs, PROGRESSIONS):
        r = simulate(tp, sl, mt, prog)
        rows.append((tp, sl, mt, prog, r))

    # ordenar por P(lucro) desc, mediana desc
    rows.sort(key=lambda x: (-x[4]["p_lucro"], -x[4]["median"]))

    print(f"  {'TP':<5}{'SL':<5}{'MaxT':<6}{'Stake':<11}{'P(lucro)':<10}"
          f"{'Mediana':<9}{'Média':<8}{'P5':<8}{'P(TP)':<8}{'P(SL)':<8}")
    print(f"  {'-'*4} {'-'*4} {'-'*5} {'-'*10} {'-'*9} {'-'*8} {'-'*7} {'-'*7} {'-'*7} {'-'*7}")
    for tp, sl, mt, prog, r in rows[:20]:
        print(f"  {tp:<5}{sl:<5}{mt:<6}{prog:<11}{r['p_lucro']:>7.1%}  "
              f"{r['median']:>+7.2f}  {r['mean']:>+6.2f}  {r['p5']:>+6.2f}  "
              f"{r['p_tp']:>6.1%}  {r['p_sl']:>6.1%}")

    print("\n  --- Top 10 por MEDIANA (consistência) ---")
    rows.sort(key=lambda x: (-x[4]["median"], -x[4]["p_lucro"]))
    print(f"  {'TP':<5}{'SL':<5}{'MaxT':<6}{'Stake':<11}{'P(lucro)':<10}"
          f"{'Mediana':<9}{'Média':<8}{'P5':<8}{'P(TP)':<8}{'P(SL)':<8}")
    for tp, sl, mt, prog, r in rows[:10]:
        print(f"  {tp:<5}{sl:<5}{mt:<6}{prog:<11}{r['p_lucro']:>7.1%}  "
              f"{r['median']:>+7.2f}  {r['mean']:>+6.2f}  {r['p5']:>+6.2f}  "
              f"{r['p_tp']:>6.1%}  {r['p_sl']:>6.1%}")


if __name__ == "__main__":
    main()
