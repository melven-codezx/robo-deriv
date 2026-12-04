"""
core/marti.py — MARTI-ESCUDO: martingale de recuperação PARCIAL com teto duro.

Design próprio (não é o martingale clássico):
  - Recuperação parcial (75%): multiplicadores menores -> menos capital
  - Teto de profundidade (3-4): perda máxima por ciclo CONHECIDA
  - Ciclo: começa em base_stake; perda -> sobe stake p/ recuperar lost+alvo
  - Vitória -> lucro ~alvo e RESET; teto atingido -> aceita perda e RESET
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class MartiConfig:
    name: str = "MartiEscudo60"
    contract_type: str = "DIGITUNDER"
    barrier: str = "6"
    win_prob: float = 0.60
    profit_factor: float = 0.613     # rácio payout medido (1.613) - 1
    base_stake: float = 1.00
    recovery: float = 0.75           # fração do alvo recuperada por vitória
    max_depth: int = 4
    max_stake: float = 25.0


class MartiEscudo:
    def __init__(self, cfg: MartiConfig):
        self.cfg = cfg
        self.lost = 0.0
        self.depth = 0
        self.total_pnl = 0.0
        self.cycles = 0
        self.cycle_losses = 0

    def reset(self) -> None:
        self.lost = 0.0
        self.depth = 0

    def next_stake(self) -> float:
        if self.depth == 0:
            return self.cfg.base_stake
        s = (self.lost + self.cfg.recovery) / self.cfg.profit_factor
        return round(min(s, self.cfg.max_stake), 2)

    @property
    def ladder(self) -> list[float]:
        """Escada REAL de stakes por profundidade (0..max_depth-1), com teto aplicado."""
        out: list[float] = []
        lost = 0.0
        for d in range(self.cfg.max_depth):
            s = self.cfg.base_stake if d == 0 else round(
                min((lost + self.cfg.recovery) / self.cfg.profit_factor, self.cfg.max_stake), 2)
            out.append(round(s, 2))
            lost += s
        return out

    @property
    def max_exposure(self) -> float:
        """Exposição máxima teórica de um ciclo (soma dos passos até ao teto)."""
        return round(sum(self.ladder), 2)

    def record(self, won: bool, stake: float) -> float:
        """Regista entrada. Devolve lucro do ciclo (>0 verde, <0 vermelho, 0 = em curso)."""
        if won:
            profit = round(stake * self.cfg.profit_factor - self.lost, 4)
            self.total_pnl = round(self.total_pnl + profit, 4)
            self.cycles += 1
            self.reset()
            return profit
        self.lost = round(self.lost + stake, 4)
        self.depth += 1
        if self.depth >= self.cfg.max_depth:
            loss = -self.lost
            self.total_pnl = round(self.total_pnl + loss, 4)
            self.cycles += 1
            self.cycle_losses += 1
            self.reset()
            return loss
        return 0.0
