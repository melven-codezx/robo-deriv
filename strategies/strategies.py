"""
strategies/strategies.py — Estratégias para o mercado de Dígitos (Deriv).

Cada estratégia recebe o histórico de dígitos ANTERIORES (sem lookahead)
e devolve um sinal (contract_type, barrier) ou None (não operar).

  1. DiffersGrinder  — EV ótimo medido (−1.9%): DIGITDIFF, barrier=último dígito
  2. EvenOddFixed    — baseline: DIGITEVEN fixo
  3. StreakFade      — após 6+ paridades iguais, aposta a paridade oposta
  4. HotDigitDiffers — DIFFERS no dígito menos frequente dos últimos 50
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class TradeSignal:
    contract_type: str
    barrier: Optional[str]


class Strategy:
    name: str = "base"

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        raise NotImplementedError


class DiffersGrinder(Strategy):
    """DIGITDIFF sempre (90% vitória, melhor EV medido: −1.9%)."""
    name = "DiffersGrinder"

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        barrier = str(history[-1]) if history else "5"
        return TradeSignal("DIGITDIFF", barrier)


class EvenOddFixed(Strategy):
    """Baseline de referência: sempre DIGITEVEN."""
    name = "EvenOddFixed"

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        return TradeSignal("DIGITEVEN", None)


class StreakFade(Strategy):
    """Se os últimos 6 dígitos tiverem a mesma paridade, aposta na oposta."""
    name = "StreakFade"
    streak_len = 6

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        if len(history) < self.streak_len:
            return None
        last = history[-self.streak_len:]
        par = {d % 2 for d in last}
        if len(par) == 1:
            if par == {0}:
                return TradeSignal("DIGITODD", None)   # fade de pares
            return TradeSignal("DIGITEVEN", None)      # fade de ímpares
        return None


class HotDigitDiffers(Strategy):
    """DIFFERS contra o dígito menos frequente dos últimos 50 ticks."""
    name = "HotDigitDiffers"
    window = 50

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        if len(history) < self.window:
            return None
        c = Counter(history[-self.window:])
        cold = min(range(10), key=lambda d: c.get(d, 0))
        return TradeSignal("DIGITDIFF", str(cold))


class FadeParity5(Strategy):
    """PULSE FADE: 5 paridades iguais seguidas -> aposta na paridade OPosta (Even/Odd)."""
    name = "FadeParity5"
    streak_len = 5

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        if len(history) < self.streak_len:
            return None
        last = history[-self.streak_len:]
        if len({d % 2 for d in last}) == 1:
            if last[0] % 2 == 0:
                return TradeSignal("DIGITODD", None)   # fade de pares
            return TradeSignal("DIGITEVEN", None)      # fade de ímpares
        return None


class OverOne(Strategy):
    """Over 1 fixo: ganha se o dígito for > 1 (80% teórico)."""
    name = "OverOne"

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        return TradeSignal("DIGITOVER", "1")


class UnderSeven(Strategy):
    """Under 7 fixo: ganha se o dígito for < 7 (70% teórico)."""
    name = "UnderSeven"

    def signal(self, history: List[int]) -> Optional[TradeSignal]:
        return TradeSignal("DIGITUNDER", "7")


ALL_STRATEGIES = [DiffersGrinder(), EvenOddFixed(), StreakFade(), HotDigitDiffers()]

# Probabilidades teóricas de vitória (dígitos uniformes) — para cálculo de EV
WIN_PROBS = {
    "DIGITMATCH": lambda b: 0.1,
    "DIGITDIFF": lambda b: 0.9,
    "DIGITEVEN": lambda b: 0.5,
    "DIGITODD": lambda b: 0.5,
    "DIGITOVER": lambda b: (9 - int(b)) / 10,
    "DIGITUNDER": lambda b: int(b) / 10,
}

STRATEGY_REGISTRY = {
    "differs": DiffersGrinder,
    "evenodd": EvenOddFixed,
    "streakfade": StreakFade,
    "hotdigit": HotDigitDiffers,
    "fade5": FadeParity5,
    "over1": OverOne,
    "under7": UnderSeven,
}


def get_strategy(name: str) -> Strategy:
    key = str(name).lower()
    if key not in STRATEGY_REGISTRY:
        raise ValueError(
            f"Estratégia desconhecida: {name!r}. Opções: {sorted(STRATEGY_REGISTRY)}"
        )
    return STRATEGY_REGISTRY[key]()


def win_prob_of(contract_type: str, barrier) -> float:
    return WIN_PROBS[contract_type](barrier)
