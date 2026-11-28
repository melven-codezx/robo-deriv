"""
ETAPA 4.5 — Otimização ao nível do DIA (farming consistente).

DIA = sequência de sessões (TP=+1, SL=5, MaxT=100, stake moderado)
      até atingir o TP diário, o SL diário, ou 5 perdas consecutivas.

Grade: TP diário × SL diário. Objetivo: maximizar P(dia verde) com
mediana positiva e cauda limitada.

Uso: .venv/bin/python scripts/optimize_daily.py
"""
from __future__ import annotations

import random
from itertools import product

WIN_PROB = 0.90
WIN_GAIN = 0.09
PROG = (1.0, 1.0, 2.0, 2.0, 3.0)

# parâmetros de sessão fixos (do grid anterior)
S_TP, S_SL, S_MAXT, S_CONSEC = 1.0, 5.0, 100, 5

N_DAYS = 5000


def simulate_session(rng):
    pnl, step, consec, trades = 0.0, 0, 0, 0
    while trades < S_MAXT:
        stake = min(PROG[min(step, len(PROG) - 1)], 3.0)
        if rng.random() < WIN_PROB:
            pnl += stake * WIN_GAIN
            step, consec = 0, 0
        else:
            pnl -= stake
            step = min(step + 1, len(PROG) - 1)
            consec += 1
        trades += 1
        if pnl >= S_TP or pnl <= -S_SL or consec >= S_CONSEC:
            break
    return pnl


def simulate_day(rng, day_tp, day_sl, max_sessions=30):
    total, sessions = 0.0, 0
    while sessions < max_sessions:
        total += simulate_session(rng)
        sessions += 1
        if total >= day_tp or total <= -day_sl:
            break
    return total, sessions


def main():
    print("  ETAPA 4.5 — Otimização DIÁRIA (sessões TP+1/SL-5/MaxT100)\n")
    results = []
    for tp, sl in product([2, 3, 5, 8, 10, 20], [5, 10, 20]):
        rng = random.Random(123)
        days = [simulate_day(rng, tp, sl) for _ in range(N_DAYS)]
        pnls = sorted(d for d, _ in days)
        ns = sum(s for _, s in days) / len(days)
        n = len(pnls)
        green = sum(1 for p in pnls if p > 0) / n
        results.append((tp, sl, green, pnls[n // 2], sum(pnls) / n,
                        pnls[int(n * 0.05)], pnls[int(n * 0.95)], ns))

    results.sort(key=lambda x: (-x[2], -x[3]))
    print(f"  {'TPd':<6}{'SLd':<6}{'P(dia verde)':<14}{'Mediana':<10}"
          f"{'Média':<9}{'P5':<9}{'P95':<9}{'Sessões':<9}")
    print(f"  {'-'*5} {'-'*5} {'-'*13} {'-'*9} {'-'*8} {'-'*8} {'-'*8} {'-'*8}")
    for tp, sl, green, med, mean, p5, p95, ns in results:
        print(f"  {tp:<6}{sl:<6}{green:>11.1%}   {med:>+8.2f}  {mean:>+7.2f}  "
              f"{p5:>+7.2f}  {p95:>+7.2f}  {ns:>6.1f}")

    best = results[0]
    print(f"""
  🏆 RECOMENDADO: TP diário = +{best[0]}  |  SL diário = -{best[1]}
     P(dia verde) = {best[2]:.1%} | mediana = {best[3]:+.2f} | cauda P5 = {best[5]:+.2f}
  NOTA: média diária = {best[4]:+.2f} (margem estrutural da plataforma).
        O objetivo é consistência (maioria de dias verdes) com risco limitado,
        NÃO crescimento infinito — a margem de -1.9% por stake é inegociável
        enquanto os payouts se mantiverem em 1.09.""")


if __name__ == "__main__":
    main()
