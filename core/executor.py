"""
core/executor.py — Motor de execução (conta DEMO apenas) com estratégias TROCÁVEIS.

Fluxo de uma operação:
  1. REST: verificar conta DEMO (3 camadas de segurança)
  2. OTP -> WS /ws/demo
  3. Guardas diárias (trades/dia, SL/TP diários)
  4. Histórico de dígitos -> SINAL da estratégia configurada (STRATEGY)
     (com espera opcional por sinal, para estratégias por evento)
  5. Proposal -> gate do Payout Sniper (rácio payout/ask + EV)
  6. Buy -> proposal_open_contract até resolução
  7. Registo em logs/trades.csv + data/daily_state.json

SEGURANÇA: RealAccountError aborta tudo se detetar conta/URL real.
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import time as time_mod
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Optional

from core.deriv_client import DerivClient, last_digit_from_quote
from core.rest_api import DerivREST, RealAccountError
from strategies.strategies import get_strategy, win_prob_of

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRADES_LOG = os.path.join(BASE_DIR, "logs", "trades.csv")
DAILY_STATE = os.path.join(BASE_DIR, "data", "daily_state.json")


@dataclass
class TradeResult:
    timestamp: str
    symbol: str
    contract_type: str
    barrier: str
    stake: float
    ask_price: float
    payout: float
    ev_pct: float
    contract_id: str
    status: str          # won | lost | dry_run | skipped
    profit: float
    balance_after: Optional[float]
    note: str


class DigitTrader:
    def __init__(
        self,
        app_id: str,
        token: str,
        symbol: str = "R_100",
        dry_run: bool = False,
        stake: float = 10.0,
        min_payout_ratio: float = 1.085,
        stake_min: float = 1.0,
        stake_max: float = 50.0,
        daily_stop_loss: float = 10.0,
        daily_take_profit: float = 20.0,
        max_trades_per_day: int = 3,
        strategy_name: str = "over1",
        wait_minutes: float = 0.0,
        override: bool = False,   # lote ordenado pelo Supervisor: ignora guardas diárias
    ):
        self.rest = DerivREST(app_id=app_id, token=token)
        self.symbol = symbol
        self.dry_run = dry_run
        self.stake = stake
        self.min_payout_ratio = min_payout_ratio
        self.stake_min = stake_min
        self.stake_max = stake_max
        self.daily_stop_loss = daily_stop_loss
        self.daily_take_profit = daily_take_profit
        self.max_trades_per_day = max_trades_per_day
        self.strategy_name = strategy_name
        self.strategy = get_strategy(strategy_name)
        self.wait_minutes = wait_minutes
        self.override = override

    # ---------------------------------------------------------- estado diário
    def _load_daily_state(self) -> dict:
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if os.path.exists(DAILY_STATE):
            with open(DAILY_STATE) as f:
                state = json.load(f)
            if state.get("date") == today:
                return state
        return {"date": today, "trades": 0, "pnl": 0.0}

    def _save_daily_state(self, state: dict) -> None:
        os.makedirs(os.path.dirname(DAILY_STATE), exist_ok=True)
        with open(DAILY_STATE, "w") as f:
            json.dump(state, f, indent=2)

    # ---------------------------------------------------------- logging
    def _log_trade(self, r: TradeResult) -> None:
        os.makedirs(os.path.dirname(TRADES_LOG), exist_ok=True)
        new_file = not os.path.exists(TRADES_LOG)
        with open(TRADES_LOG, "a", newline="") as f:
            w = csv.writer(f)
            if new_file:
                w.writerow(list(asdict(r).keys()))
            w.writerow(list(asdict(r).values()))

    # ---------------------------------------------------------- operação
    async def run(self) -> TradeResult:
        now = datetime.now(timezone.utc).isoformat()

        # --- (1) conta DEMO, verificação estrita ---
        demo = self.rest.get_demo_account()
        state = self._load_daily_state()

        # --- guardas diárias (ignoradas apenas em lote ordenado pelo Supervisor) ---
        if not self.override:
            if state["trades"] >= self.max_trades_per_day and not self.dry_run:
                return self._skip(
                    now,
                    f"limite atingido: {state['trades']}/{self.max_trades_per_day} "
                    f"trades hoje (Protocolo = {self.max_trades_per_day} trades/dia)",
                )
            if state["pnl"] <= -self.daily_stop_loss:
                return self._skip(now, f"STOP-LOSS DIÁRIO atingido ({state['pnl']:+.2f})")
            if state["pnl"] >= self.daily_take_profit:
                return self._skip(now, f"TAKE-PROFIT DIÁRIO atingido ({state['pnl']:+.2f})")

        # --- stake fixo ---
        balance = float(demo["balance"])
        stake = round(min(max(self.stake, self.stake_min), self.stake_max), 2)

        # --- (2) OTP + WS demo ---
        ws_url = self.rest.get_demo_ws_url(demo["account_id"])
        client = DerivClient(ws_url=ws_url)
        await client.connect()
        try:
            # saldo via WS + loginid (defesa em profundidade)
            bal_resp = await client.send({"balance": 1})
            bal = bal_resp.get("balance", {})
            loginid = str(bal.get("loginid", ""))
            if loginid.upper().startswith("CR"):
                raise RealAccountError(f"loginid {loginid} parece conta REAL — BLOQUEADO")
            balance = float(bal.get("balance", balance))

            # --- (4) sinal da estratégia (com espera opcional) ---
            deadline = time_mod.time() + self.wait_minutes * 60
            signal = None
            digits: list[int] = []
            while True:
                hist = await client.ticks_history(self.symbol, count=12)
                prices = hist.get("history", {}).get("prices", [])
                digits = [last_digit_from_quote(p) for p in prices]
                signal = self.strategy.signal(digits)
                if signal is not None:
                    break
                if time_mod.time() >= deadline:
                    return self._skip(
                        now,
                        f"sem sinal da estratégia {self.strategy_name} "
                        f"(últimos dígitos: {digits[-5:]})",
                        stake=stake, barrier=str(digits[-1]) if digits else "-",
                    )
                await asyncio.sleep(20)

            ct = signal.contract_type
            barrier = signal.barrier

            # --- (5) proposal + Payout Sniper (gate por RÁCIO payout/ask) ---
            resp = await client.proposal(ct, stake, self.symbol, barrier=barrier)
            prop = resp.get("proposal", {})
            ask = float(prop.get("ask_price", 0))
            payout = float(prop.get("payout", 0))
            ratio = payout / ask if ask else 0.0
            wp = win_prob_of(ct, barrier)
            ev_pct = (wp * ratio - 1) * 100
            if ratio < self.min_payout_ratio:
                return self._skip(
                    now,
                    f"Payout Sniper: rácio {ratio:.4f} < mínimo {self.min_payout_ratio:.4f} "
                    f"(EV {ev_pct:+.2f}%) — sem operação",
                    stake=stake, ask=ask, payout=payout, ev=ev_pct,
                    barrier=str(barrier) if barrier is not None else "-",
                )
            edge_note = ""
            if ev_pct > 0:  # EV >= 0 — oportunidade rara, escalar stake
                stake = round(min(stake * 3, self.stake_max), 2)
                edge_note = f" [EDGE +EV ({ev_pct:+.2f}%): stake triplicado -> {stake:.2f}]"

            if self.dry_run:
                r = TradeResult(now, self.symbol, ct,
                                str(barrier) if barrier is not None else "-",
                                stake, ask, payout, ev_pct, "-", "dry_run", 0.0, balance,
                                f"DRY-RUN [{self.strategy_name}]: proposal validada, "
                                f"buy NÃO executado")
                self._log_trade(r)
                return r

            # --- (6) buy ---
            buy_resp = await client.buy(prop.get("id"), ask)
            buy = buy_resp.get("buy", {})
            cid = str(buy.get("contract_id", ""))
            profit = 0.0
            status = "open"
            # --- (7) monitorização ---
            for _ in range(90):
                await asyncio.sleep(1)
                poc = await client.proposal_open_contract(int(cid))
                c = poc.get("proposal_open_contract", {})
                status = str(c.get("status", ""))
                if status in ("won", "lost"):
                    profit = float(c.get("profit", 0) or 0)
                    break
            bal_after = None
            try:
                b2 = await client.send({"balance": 1})
                bal_after = float(b2.get("balance", {}).get("balance", 0))
            except Exception:
                pass

            r = TradeResult(now, self.symbol, ct,
                            str(barrier) if barrier is not None else "-",
                            stake, ask, payout, ev_pct, cid, status, profit, bal_after,
                            f"estratégia [{self.strategy_name}]"
                            f"{' [lote Supervisor: guardas ignoradas]' if self.override else ''}"
                            f"{edge_note}")
            self._log_trade(r)
            state["trades"] += 1
            state["pnl"] = round(state["pnl"] + profit, 2)
            self._save_daily_state(state)
            return r
        finally:
            await client.close()

    def _skip(self, now: str, note: str, stake: float = 0.0, ask: float = 0.0,
              payout: float = 0.0, ev: float = 0.0, barrier: str = "-") -> TradeResult:
        r = TradeResult(now, self.symbol, "-", barrier, stake, ask, payout,
                        ev, "-", "skipped", 0.0, None, note)
        self._log_trade(r)
        return r
