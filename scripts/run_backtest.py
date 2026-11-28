"""
ETAPA 4.3 — Backtest + Monte Carlo das estratégias de Dígitos.

1. Backtest nos dados REAIS recolhidos (data/ticks_*.csv)
2. Monte Carlo (dígitos uniformes) para as 4 estratégias
3. Análise de sensibilidade do DiffersGrinder (TP/SL)

Uso: .venv/bin/python scripts/run_backtest.py [SIMBOLO]
"""
from __future__ import annotations

import csv
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.backtester import Backtester, monte_carlo  # noqa: E402
from core.risk import RiskConfig  # noqa: E402
from strategies.strategies import ALL_STRATEGIES, DiffersGrinder  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SYMBOL = sys.argv[1] if len(sys.argv) > 1 else "R_100"


def sep(title: str) -> None:
    print(f"\n{'=' * 64}\n  {title}\n{'=' * 64}")


def load_payouts(symbol: str) -> dict:
    with open(os.path.join(BASE_DIR, "data", f"payouts_{symbol}.json")) as f:
        data = json.load(f)
    out = {}
    for r in data["results"]:
        if "error" in r:
            continue
        out[(r["contract_type"], None if r["barrier"] is None else str(r["barrier"]))] = r["payout"]
    return out


def load_digits(symbol: str) -> list[int]:
    digits = []
    with open(os.path.join(BASE_DIR, "data", f"ticks_{symbol}.csv")) as f:
        for row in csv.DictReader(f):
            digits.append(int(row["digit"]))
    return digits


def main() -> None:
    payouts = load_payouts(SYMBOL)
    digits = load_digits(SYMBOL)
    print(f"  Backtest | símbolo: {SYMBOL} | {len(digits)} dígitos reais | "
          f"{len(payouts)} payouts medidos")

    risk_cfg = RiskConfig(base_stake=1.0, daily_stop_loss=10.0,
                          daily_take_profit=20.0, max_consecutive_losses=5)
    bt = Backtester(payouts, risk_cfg)

    # ---------------------------------------------------------- 1
    sep("1) BACKTEST NOS DADOS REAIS (2 000 ticks de R_100)")
    print(f"  {'Estratégia':<18}{'Trades':<9}{'Vitórias':<10}{'Win%':<8}"
          f"{'PnL':<10}{'MaxDD':<9}{'Paragem':<22}")
    print(f"  {'-'*17} {'-'*8} {'-'*9} {'-'*7} {'-'*9} {'-'*8} {'-'*21}")
    for strat in ALL_STRATEGIES:
        res = bt.run(strat, digits)
        print(f"  {res.strategy:<18}{res.n_trades:<9}{res.n_wins:<10}"
              f"{100*res.win_rate:>5.1f}%  {res.pnl:>+8.2f}  {res.max_drawdown:>7.2f}  "
              f"{str(res.stop_reason or 'dados esgotados'):<22}")

    # ---------------------------------------------------------- 2
    sep("2) MONTE CARLO — 5 000 SESSÕES (dígitos uniformes, 400 ticks/sessão)")
    print(f"  {'Estratégia':<18}{'P(lucro)':<11}{'PnL médio':<12}{'Mediana':<10}"
          f"{'P5':<8}{'P95':<8}{'Trades':<9}")
    print(f"  {'-'*17} {'-'*10} {'-'*11} {'-'*9} {'-'*7} {'-'*7} {'-'*8}")
    mc_results = {}
    for strat in ALL_STRATEGIES:
        mc = monte_carlo(strat, bt, n_sessions=5000, trades_per_session=400, seed=42)
        mc_results[strat.name] = mc
        print(f"  {strat.name:<18}{mc['p_profit']:>8.1%}   {mc['mean_pnl']:>+10.2f}  "
              f"{mc['median_pnl']:>+8.2f}  {mc['p5']:>+6.2f}  {mc['p95']:>+6.2f}  "
              f"{mc['avg_trades']:>6.0f}")

    # ---------------------------------------------------------- 3
    sep("3) SENSIBILIDADE DiffersGrinder — variações de TP/SL")
    combos = [
        (5, 10), (10, 10), (20, 10), (20, 20), (30, 15), (50, 25), (100, 50),
    ]
    print(f"  {'TP':<7}{'SL':<7}{'P(lucro)':<11}{'PnL médio':<12}{'P(TP)':<9}"
          f"{'P(SL)':<9}{'P(pausa)':<11}{'Trades':<9}")
    print(f"  {'-'*6} {'-'*6} {'-'*10} {'-'*11} {'-'*8} {'-'*8} {'-'*10} {'-'*8}")
    for tp, sl in combos:
        cfg = RiskConfig(base_stake=1.0, daily_stop_loss=sl, daily_take_profit=tp,
                         max_consecutive_losses=5)
        btx = Backtester(payouts, cfg)
        mc = monte_carlo(DiffersGrinder(), btx, n_sessions=5000, trades_per_session=400, seed=7)
        reasons = mc["stop_reasons"]
        total = mc["n_sessions"]
        p_tp = reasons.get("TAKE_PROFIT", 0) / total
        p_sl = reasons.get("STOP_LOSS", 0) / total
        p_pause = reasons.get("MAX_CONSECUTIVE_LOSSES", 0) / total
        print(f"  {tp:<7}{sl:<7}{mc['p_profit']:>8.1%}   {mc['mean_pnl']:>+10.2f}  "
              f"{p_tp:>6.1%}  {p_sl:>6.1%}  {p_pause:>8.1%}   {mc['avg_trades']:>6.0f}")

    print("""
  ==============================================================
  NOTA METODOLÓGICA
  - Dígitos simulados uniformes (confirmado pelo χ² nos dados reais)
  - Payouts reais medidos na conta demo (payouts_R_100.json)
  - Sessão termina em: TP atingido | SL atingido | 5 perdas seguidas
  - Sem lookahead: cada decisão usa apenas dígitos passados
  ==============================================================""")


if __name__ == "__main__":
    main()
