"""
ETAPA 4.6 — Comparação de ESTRUTURAS DE DIA para farming consistente.

A) 1 sessão/dia (TP+1 / SL-5 / MaxT100)
B) 1 trade/dia hit-and-run (Differs, stake 10)
C) Ciclos TP+1/SL-3 até à 1ª perda (máx. 5 ciclos)
D) 2 ciclos/dia (TP+1/SL-3) + stop diário -10

Métricas: P(dia verde), mediana, cauda P5, P95.

Uso: .venv/bin/python scripts/optimize_day_structures.py
"""
from __future__ import annotations

import random

WIN_PROB = 0.90
WIN_GAIN = 0.09
PROG = (1.0, 1.0, 2.0, 2.0, 3.0)
N_DAYS = 20000


def session(rng, tp, sl, maxt=100, consec_max=5):
    pnl, step, consec, trades = 0.0, 0, 0, 0
    while trades < maxt:
        stake = min(PROG[min(step, len(PROG) - 1)], 3.0)
        if rng.random() < WIN_PROB:
            pnl += stake * WIN_GAIN
            step, consec = 0, 0
        else:
            pnl -= stake
            step = min(step + 1, len(PROG) - 1)
            consec += 1
        trades += 1
        if pnl >= tp or pnl <= -sl or consec >= consec_max:
            break
    return pnl


def struct_A(rng):
    return session(rng, 1.0, 5.0), "sessão única"


def struct_B(rng):
    stake = 10.0
    pnl = stake * WIN_GAIN if rng.random() < WIN_PROB else -stake
    return pnl, "1 trade"


def struct_C(rng):
    total = 0.0
    for _ in range(5):
        p = session(rng, 1.0, 3.0, maxt=50, consec_max=3)
        total += p
        if p < 0:      # primeira perda termina o dia
            break
    return total, "ciclos até perda"


def struct_D(rng):
    total = 0.0
    for _ in range(2):
        total += session(rng, 1.0, 3.0, maxt=50, consec_max=3)
        if total <= -10:
            break
    return total, "2 ciclos"


def main():
    print("  ETAPA 4.6 — Estruturas de DIA (20 000 dias simulados cada)\n")
    structs = [("A: sessão única TP1/SL5", struct_A),
               ("B: 1 trade/dia (stake 10)", struct_B),
               ("C: ciclos até 1ª perda", struct_C),
               ("D: 2 ciclos + SL diário", struct_D)]

    print(f"  {'Estrutura':<28}{'P(verde)':<11}{'Mediana':<10}{'Média':<9}"
          f"{'P5':<9}{'P95':<9}{'Pior':<9}")
    print(f"  {'-'*27} {'-'*10} {'-'*9} {'-'*8} {'-'*8} {'-'*8} {'-'*8}")
    for name, fn in structs:
        rng = random.Random(2026)
        days = [fn(rng)[0] for _ in range(N_DAYS)]
        days.sort()
        n = len(days)
        green = sum(1 for d in days if d > 0) / n
        print(f"  {name:<28}{green:>8.1%}   {days[n//2]:>+8.2f}  "
              f"{sum(days)/n:>+7.2f}  {days[int(n*0.05)]:>+7.2f}  "
              f"{days[int(n*0.95)]:>+7.2f}  {days[0]:>+7.2f}")

    print("""
  ==============================================================
  LEITURA:
  - P(verde) = probabilidade de o dia terminar lucrativo
  - P5 = cenário mau (5% piores dias); Pior = pior de 20 000 dias
  - Estruturas com stops apertados limitam o dano mas cortam ganhos
  - A margem -1.9%/stake mantém-se — consistência vem do formato
    "ganhos frequentes + perdas limitadas", não de previsão
  ==============================================================""")


if __name__ == "__main__":
    main()
