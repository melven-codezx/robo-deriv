"""
scripts/simulate_marti.py — Monte Carlo: MARTI-ESCUDO vs martingale clássico.

Dia = ciclos até TP diário (+5) / SL diário (-25) / máx. 30 entradas.
Cada configuração: 20 000 dias. Payouts REAIS medidos (stake 10, 2026-11-28).

Uso: .venv/bin/python scripts/simulate_marti.py
"""
from __future__ import annotations

import random
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core.marti import MartiConfig, MartiEscudo  # noqa: E402

N_DAYS = 20000
DAY_TP, DAY_SL, MAX_ENTRIES = 5.0, -25.0, 30

CONFIGS = [
    MartiConfig(name="ESCUDO60 d3 (meu)", contract_type="DIGITUNDER", barrier="6",
                win_prob=0.60, profit_factor=0.613, recovery=0.75, max_depth=3),
    MartiConfig(name="ESCUDO60 d4 (meu)", contract_type="DIGITUNDER", barrier="6",
                win_prob=0.60, profit_factor=0.613, recovery=0.75, max_depth=4),
    MartiConfig(name="ESCUDO60 r100 d4", contract_type="DIGITUNDER", barrier="6",
                win_prob=0.60, profit_factor=0.613, recovery=1.00, max_depth=4),
    MartiConfig(name="CLASSICO U5 d5", contract_type="DIGITUNDER", barrier="5",
                win_prob=0.50, profit_factor=0.923, recovery=1.00, max_depth=5,
                max_stake=50.0),
    MartiConfig(name="CLASSICO E/O d5", contract_type="DIGITODD", barrier=None,
                win_prob=0.50, profit_factor=0.923, recovery=1.00, max_depth=5,
                max_stake=50.0),
]


def sim_day(rng: random.Random, m: MartiEscudo, cfg: MartiConfig):
    day_pnl, entries = 0.0, 0
    while entries < MAX_ENTRIES:
        stake = m.next_stake()
        won = rng.random() < cfg.win_prob
        cyc = m.record(won, stake)
        if won:
            day_pnl += stake * cfg.profit_factor
        else:
            day_pnl -= stake
        entries += 1
        if day_pnl >= DAY_TP or day_pnl <= DAY_SL:
            break
    return day_pnl, entries


def main() -> None:
    print(f"  MARTI-ESCUDO vs CLÁSSICO | {N_DAYS} dias | TP diário +{DAY_TP} / "
          f"SL diário {DAY_SL} | máx {MAX_ENTRIES} entradas/dia\n")
    m = MartiEscudo(cfg)
    print(f"  {'Configuração':<20}{'P(verde)':<10}{'Mediana':<9}{'Média':<8}"
          f"{'P5':<8}{'P95':<8}{'Pior':<8}{'Expo.máx':<10}{'P(ciclo X)':<11}{'Entradas':<9}")
    print(f"  {'-'*19} {'-'*9} {'-'*8} {'-'*7} {'-'*7} {'-'*7} {'-'*7} {'-'*9} {'-'*10} {'-'*8}")

    for cfg in CONFIGS:
        rng = random.Random(2026)
        days = []
        entries_sum = 0
        m = MartiEscudo(cfg)
        for _ in range(N_DAYS):
            m2 = MartiEscudo(cfg)
            d, e = sim_day(rng, m2, cfg)
            days.append(d)
            entries_sum += e
        days.sort()
        n = len(days)
        green = sum(1 for d in days if d > 0) / n
        print(f"  {cfg.name:<20}{green:>7.1%}   {days[n//2]:>+7.2f}  {sum(days)/n:>+6.2f}  "
              f"{days[int(n*0.05)]:>+6.2f}  {days[int(n*0.95)]:>+6.2f}  {days[0]:>+6.2f}  "
              f"{m.max_exposure:>7.2f}   {(1 - cfg.win_prob) ** cfg.max_depth:>8.2%}   "
              f"{entries_sum/n:>6.1f}")

    print("""
  ==============================================================
  LEITURA HONESTA:
  - P(ciclo X) = prob. de atingir o teto (ciclo vermelho) = p_perda^profundidade
  - Martingale NÃO cria vantagem: redistribui (muitos ciclos verdes,
    raros ciclos vermelhos). O EV mantém-se negativo.
  - ESCUDO usa recuperação parcial (75%) -> menos capital exposto
    que o clássico, com ciclo vermelho igualmente raro.
  - Capital necessário ≈ exposição máxima do ciclo + folga.
  ==============================================================""")


if __name__ == "__main__":
    main()
