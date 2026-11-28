"""
core/risk.py — Gestão de risco rigorosa (ETAPA 4/5).

Regras (config/.env):
  - Stake base por operação
  - Stop-loss diário (ao atingir, o agente PARA)
  - Take-profit diário (ao atingir, o agente PAUSA — farming)
  - Máximo de perdas consecutivas antes de pausa
  - Progressão de stake MODERADA pós-perda (tampada, NUNCA martingale puro)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class RiskConfig:
    base_stake: float = 1.0
    daily_stop_loss: float = 10.0
    daily_take_profit: float = 20.0
    max_consecutive_losses: int = 5
    # máximo de operações por sessão (None = sem limite) — controlo de frequência
    max_trades_per_session: int | None = None
    # multiplicadores de stake após perdas consecutivas (tampado)
    progression: tuple = (1.0, 1.0, 2.0, 2.0, 3.0)
    max_stake_multiplier: float = 3.0


class RiskManager:
    """Controla stake, limites diários e sequências de perdas."""

    def __init__(self, config: RiskConfig):
        self.cfg = config
        self.session_pnl = 0.0
        self.consecutive_losses = 0
        self.loss_step = 0
        self.n_trades = 0
        self.n_wins = 0
        self.peak_pnl = 0.0
        self.max_drawdown = 0.0
        self.stopped_reason: Optional[str] = None

    # ---------------------------------------------------------- stake
    def next_stake(self) -> float:
        mult = self.cfg.progression[min(self.loss_step, len(self.cfg.progression) - 1)]
        mult = min(mult, self.cfg.max_stake_multiplier)
        return round(self.cfg.base_stake * mult, 2)

    # ---------------------------------------------------------- registo
    def record(self, pnl: float, won: bool) -> None:
        self.session_pnl += pnl
        self.n_trades += 1
        self.n_wins += int(won)
        if won:
            self.consecutive_losses = 0
            self.loss_step = 0
        else:
            self.consecutive_losses += 1
            self.loss_step = min(self.loss_step + 1, len(self.cfg.progression) - 1)
        self.peak_pnl = max(self.peak_pnl, self.session_pnl)
        self.max_drawdown = max(self.max_drawdown, self.peak_pnl - self.session_pnl)

    # ---------------------------------------------------------- limites
    def stop_reason(self) -> Optional[str]:
        if self.session_pnl >= self.cfg.daily_take_profit:
            return "TAKE_PROFIT"
        if self.session_pnl <= -self.cfg.daily_stop_loss:
            return "STOP_LOSS"
        if self.consecutive_losses >= self.cfg.max_consecutive_losses:
            return "MAX_CONSECUTIVE_LOSSES"
        return None

    @property
    def win_rate(self) -> float:
        return self.n_wins / self.n_trades if self.n_trades else 0.0
