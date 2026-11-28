"""
core/backtester.py — Backtest de estratégias de Dígitos com payouts reais.

REGRAS ANTI-LOOKAHEAD:
  - Para cada tick i, a estratégia vê APENAS history = digits[:i]
  - O resultado é avaliado em digits[i]
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import List, Optional

from core.risk import RiskConfig, RiskManager
from strategies.strategies import Strategy, TradeSignal


@dataclass
class TradeRecord:
    idx: int
    contract_type: str
    barrier: Optional[str]
    stake: float
    won: bool
    pnl: float
    digit: int


@dataclass
class SessionResult:
    strategy: str
    n_trades: int
    n_wins: int
    win_rate: float
    pnl: float
    max_drawdown: float
    stop_reason: Optional[str]
    trades: List[TradeRecord] = field(default_factory=list)


def is_win(digit: int, contract_type: str, barrier: Optional[str]) -> bool:
    if contract_type == "DIGITDIFF":
        return digit != int(barrier)
    if contract_type == "DIGITMATCH":
        return digit == int(barrier)
    if contract_type == "DIGITEVEN":
        return digit % 2 == 0
    if contract_type == "DIGITODD":
        return digit % 2 == 1
    if contract_type == "DIGITOVER":
        return digit > int(barrier)
    if contract_type == "DIGITUNDER":
        return digit < int(barrier)
    raise ValueError(contract_type)


class Backtester:
    def __init__(self, payouts: dict, risk_cfg: RiskConfig):
        # payouts: {(contract_type, barrier_or_None): payout_float}
        self.payouts = payouts
        self.risk_cfg = risk_cfg

    def payout_of(self, signal: TradeSignal) -> float:
        key = (signal.contract_type, signal.barrier)
        if key in self.payouts:
            return self.payouts[key]
        key2 = (signal.contract_type, None)
        if key2 in self.payouts:
            return self.payouts[key2]
        raise KeyError(
            f"Payout não medido para {signal.contract_type} barrier={signal.barrier!r} "
            f"— medir antes de simular (evita resultados falsos)"
        )

    def run(self, strategy: Strategy, digits: List[int]) -> SessionResult:
        risk = RiskManager(self.risk_cfg)
        trades: List[TradeRecord] = []
        for i in range(len(digits)):
            reason = risk.stop_reason()
            if reason:
                break
            if (self.risk_cfg.max_trades_per_session is not None
                    and risk.n_trades >= self.risk_cfg.max_trades_per_session):
                break
            signal = strategy.signal(digits[:i])
            if signal is None:
                continue
            stake = risk.next_stake()
            won = is_win(digits[i], signal.contract_type, signal.barrier)
            payout = self.payout_of(signal)
            pnl = round(stake * (payout - 1.0), 4) if won else -stake
            risk.record(pnl, won)
            trades.append(TradeRecord(
                idx=i, contract_type=signal.contract_type,
                barrier=signal.barrier, stake=stake, won=won, pnl=pnl,
                digit=digits[i],
            ))
        return SessionResult(
            strategy=strategy.name,
            n_trades=risk.n_trades,
            n_wins=risk.n_wins,
            win_rate=risk.win_rate,
            pnl=round(risk.session_pnl, 2),
            max_drawdown=round(risk.max_drawdown, 2),
            stop_reason=risk.stop_reason(),
            trades=trades,
        )


def monte_carlo(
    strategy: Strategy,
    backtester: Backtester,
    n_sessions: int = 5000,
    trades_per_session: int = 400,
    seed: int = 42,
) -> dict:
    """Simula sessões com dígitos uniformes (o modelo real do mercado)."""
    rng = random.Random(seed)
    pnls, wins, trades_n = [], 0, []
    reasons: dict = {}
    dd_max = 0.0
    for _ in range(n_sessions):
        digits = [rng.randrange(10) for _ in range(trades_per_session)]
        res = backtester.run(strategy, digits)
        pnls.append(res.pnl)
        trades_n.append(res.n_trades)
        dd_max = max(dd_max, res.max_drawdown)
        reasons[res.stop_reason or "SEM_LIMITE"] = reasons.get(res.stop_reason or "SEM_LIMITE", 0) + 1
        if res.pnl > 0:
            wins += 1
    pnls_sorted = sorted(pnls)
    n = len(pnls_sorted)
    return {
        "n_sessions": n_sessions,
        "p_profit": wins / n,
        "mean_pnl": sum(pnls) / n,
        "median_pnl": pnls_sorted[n // 2],
        "p5": pnls_sorted[int(n * 0.05)],
        "p95": pnls_sorted[int(n * 0.95)],
        "best": pnls_sorted[-1],
        "worst": pnls_sorted[0],
        "avg_trades": sum(trades_n) / n,
        "max_drawdown": dd_max,
        "stop_reasons": reasons,
    }
