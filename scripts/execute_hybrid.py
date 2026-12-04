"""
scripts/execute_hybrid.py — PROTOCOLO HÍBRIDO na conta DEMO.

MOTOR PRINCIPAL: estratégia OverOne (DIGITOVER 1, 80%) com stake fixo.
RECUPERAÇÃO:     quando o motor perde, entram ciclos MARTI-ESCUDO
                 (DIGITUNDER 6, escada 1.00->2.85->7.50->19.74) até
                 recuperar o nível pré-perda -> volta ao motor.

SESSÃO: TP/SL próprios (--tp / --sl), SL RÍGIDO (stakes cortados ao floor).
SEGURANÇA: conta DEMO em 3 camadas + Payout Sniper.

Uso:
  .venv/bin/python scripts/execute_hybrid.py --tp 1.5 --sl -10
"""
from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

from websockets.exceptions import ConnectionClosed  # noqa: E402

from core.deriv_client import DerivAPIError, DerivClient  # noqa: E402
from core.marti import MartiConfig, MartiEscudo  # noqa: E402
from core.rest_api import DerivREST, DerivRESTError, RealAccountError  # noqa: E402
from core.trade_log import log_trade  # noqa: E402


class SafeClient:
    """Cliente WS com RECONEXÃO automática (rede móvel) + OTP novo + retry de RateLimit.

    Cada reconexão pede um URL novo com OTP à API REST (OTP é de uso único).
    Expõe send/proposal/buy/proposal_open_contract/close — interface do DerivClient.
    """

    def __init__(self, rest: DerivREST, account_id: str):
        self.rest = rest
        self.account_id = account_id
        self._client: DerivClient | None = None

    async def _get(self) -> DerivClient:
        if self._client is None:
            ws_url = self.rest.get_demo_ws_url(self.account_id)
            c = DerivClient(ws_url=ws_url)
            await c.connect()
            self._client = c
        return self._client

    async def _call(self, fn_name: str, *args, **kwargs):
        last = None
        for attempt in range(5):
            try:
                c = await self._get()
                return await getattr(c, fn_name)(*args, **kwargs)
            except DerivAPIError as e:
                if "RateLimit" in str(e):
                    wait = 8 * (attempt + 1)
                    print(f"    ⏳ limite de velocidade da API — a aguardar {wait}s...")
                    await asyncio.sleep(wait)
                    last = e
                    continue
                raise
            except (ConnectionClosed, OSError, EOFError, asyncio.TimeoutError) as e:
                last = e
                print(f"    🔌 ligação caiu ({type(e).__name__}) — a reconectar "
                      f"({attempt + 1}/5)...")
                try:
                    if self._client:
                        await self._client.close()
                except Exception:
                    pass
                self._client = None
                await asyncio.sleep(2 * (attempt + 1))
        raise DerivAPIError(f"Ligação instável — desistiu após 5 tentativas: {last}")

    async def send(self, payload: dict, timeout: float = 30.0) -> dict:
        return await self._call("send", payload, timeout=timeout)

    async def proposal(self, contract_type: str, amount: float, symbol: str,
                       barrier: str | None = None, duration: int = 1,
                       duration_unit: str = "t") -> dict:
        return await self._call("proposal", contract_type, amount, symbol,
                                barrier=barrier, duration=duration,
                                duration_unit=duration_unit)

    async def buy(self, proposal_id: str, price: float) -> dict:
        return await self._call("buy", proposal_id, price)

    async def proposal_open_contract(self, contract_id: int) -> dict:
        return await self._call("proposal_open_contract", contract_id)

    async def ticks_history(self, symbol: str, count: int = 200) -> dict:
        return await self._call("ticks_history", symbol, count=count)

    async def ticks(self, symbol: str):
        return await self._call("ticks", symbol)

    async def forget_all(self, kind: str = "ticks") -> dict:
        return await self._call("forget_all", kind)

    async def close(self) -> None:
        try:
            if self._client:
                await self._client.close()
        except Exception:
            pass
        self._client = None

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DAILY_STATE = os.path.join(BASE_DIR, "data", "daily_state.json")

# Motor: OverOne (payouts reais medidos: 1.220) | Recuperação: MARTI-ESCUDO60 (1.613)
MOTOR = {"contract": "DIGITOVER", "barrier": "1", "win_prob": 0.80, "min_ratio": 1.15}
ESCUDO_MIN_RATIO = 1.55
WIN_PROB_FN = {"DIGITUNDER": lambda b: int(b) / 10, "DIGITOVER": lambda b: (9 - int(b)) / 10}


def escudo_cfg(base: float, max_depth: int = 4, profit_factor: float = 0.613) -> MartiConfig:
    """MARTI-ESCUDO60 escalado pela stake base (profit_factor = payout_real - 1)."""
    return MartiConfig(
        name="MartiEscudo60", contract_type="DIGITUNDER", barrier="6",
        win_prob=0.60, profit_factor=profit_factor, base_stake=base,
        recovery=0.75, max_depth=max_depth, max_stake=round(base * 20, 2),
    )


def load_day() -> dict:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if os.path.exists(DAILY_STATE):
        with open(DAILY_STATE) as f:
            s = json.load(f)
        if s.get("date") == today:
            return s
    return {"date": today, "trades": 0, "pnl": 0.0}


def save_day(s: dict) -> None:
    os.makedirs(os.path.dirname(DAILY_STATE), exist_ok=True)  # data/ pode não existir (gitignore)
    with open(DAILY_STATE, "w") as f:
        json.dump(s, f, indent=2)


class SessionGuard:
    def __init__(self, sl: float, tp: float):
        self.sl, self.tp = sl, tp
        self.pnl = 0.0

    def headroom(self) -> float:
        return round(self.pnl - self.sl, 2)

    def done(self) -> str | None:
        if self.pnl >= self.tp:
            return "TP"
        if self.pnl <= self.sl:
            return "SL"
        return None


async def enter(client: DerivClient, symbol: str, contract: str, barrier: str,
                stake: float, min_ratio: float, tag: str, day: dict,
                duration: int = 1) -> tuple[str, float]:
    """Uma entrada completa: proposal -> Payout Sniper -> buy -> monitor."""
    prop = {}
    for attempt in range(4):
        try:
            resp = await client.proposal(contract, stake, symbol, barrier=barrier,
                                         duration=duration, duration_unit="t")
            prop = resp.get("proposal", {})
            break
        except DerivAPIError as e:
            if "RateLimit" in str(e) and attempt < 3:   # limite de velocidade
                print(f"    ⏳ limite de velocidade da API — a aguardar "
                      f"{8 * (attempt + 1)}s...")
                await asyncio.sleep(8 * (attempt + 1))
                continue
            raise
    ask = float(prop.get("ask_price", 0))
    payout = float(prop.get("payout", 0))
    ratio = payout / ask if ask else 0
    ev = (WIN_PROB_FN[contract](barrier) * ratio - 1) * 100
    now = datetime.now(timezone.utc).isoformat()
    if ratio < min_ratio:
        log_trade({"timestamp": now, "symbol": symbol, "contract_type": contract,
                   "barrier": barrier, "stake": stake, "ask_price": ask,
                   "payout": payout, "ev_pct": ev, "contract_id": "-",
                   "status": "skipped", "profit": 0.0, "balance_after": None,
                   "note": f"{tag}: Payout Sniper (rácio {ratio:.3f} < {min_ratio})"})
        return "skipped", 0.0

    buy = await client.buy(prop.get("id"), ask)
    cid = str(buy.get("buy", {}).get("contract_id", ""))
    status, profit = "open", 0.0
    waited = 0
    while waited < 150:
        await asyncio.sleep(2)
        waited += 2
        try:
            poc = await client.proposal_open_contract(int(cid))
        except DerivAPIError as e:
            if "RateLimit" in str(e):           # limite de velocidade -> esperar
                await asyncio.sleep(10)
                waited += 10
                continue
            raise
        c = poc.get("proposal_open_contract", {})
        status = str(c.get("status", ""))
        if status in ("won", "lost"):
            profit = float(c.get("profit", 0) or 0)
            break

    bal_after = None
    try:
        b = await client.send({"balance": 1})
        bal_after = b.get("balance", {}).get("balance")
    except Exception:                       # nunca falhar o log por causa do saldo
        pass
    log_trade({"timestamp": now, "symbol": symbol, "contract_type": contract,
               "barrier": barrier, "stake": stake, "ask_price": ask,
               "payout": payout, "ev_pct": ev, "contract_id": cid,
               "status": status, "profit": profit, "balance_after": bal_after,
               "note": tag})
    day["pnl"] = round(day["pnl"] + profit, 2)
    day["trades"] += 1
    save_day(day)
    return status, profit


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tp", type=float, default=1.50)
    ap.add_argument("--sl", type=float, default=-10.0)
    ap.add_argument("--flat-stake", type=float, default=1.00)
    ap.add_argument("--symbol", default="R_100")
    args = ap.parse_args()

    load_dotenv(os.path.join(BASE_DIR, "config", ".env"))
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    guard = SessionGuard(args.sl, args.tp)
    ESCUDO = escudo_cfg(args.flat_stake)

    marti = MartiEscudo(ESCUDO)
    escada = " -> ".join(f"{s:.2f}" for s in marti.ladder)
    print(f"  PROTOCOLO HÍBRIDO | {args.symbol} | SESSÃO TP +{args.tp:.2f} / SL {args.sl:.2f} (rígido)")
    print(f"  Motor: OverOne (DIGITOVER 1) stake {args.flat_stake:.2f} | "
          f"Recuperação: MARTI-ESCUDO60 (escada real {escada})")

    demo = rest.get_demo_account()
    day = load_day()
    print(f"  Conta DEMO {demo['account_id']} | PnL do dia: {day['pnl']:+.2f}")

    client = SafeClient(rest, demo["account_id"])  # reconexão automática + OTP novo por ligação
    mode = "MOTOR"
    recovery_target = 0.0
    entries = wins = losses = 0
    cycles = red_cycles = 0
    try:
        bal = await client.send({"balance": 1})
        loginid = str(bal.get("balance", {}).get("loginid", ""))
        if loginid.upper().startswith("CR"):
            raise RealAccountError(f"loginid {loginid} parece conta REAL — BLOQUEADO")
        start_balance = float(bal.get("balance", {}).get("balance", 0))

        while not guard.done():
            if mode == "MOTOR":
                available = round(start_balance + guard.pnl - 0.05, 2)
                stake = round(min(args.flat_stake, guard.headroom(), available), 2)
                if stake < 0.35:   # stake mínimo da Deriv — sem margem para operar
                    print(f"  🛑 margem insuficiente ({stake:.2f} < 0.35 mínimo) — fim")
                    break
                status, profit = await enter(client, args.symbol, MOTOR["contract"],
                                             MOTOR["barrier"], stake, MOTOR["min_ratio"],
                                             "motor[OverOne]", day)
                if status == "skipped":
                    await asyncio.sleep(5)
                    continue
                entries += 1
                guard.pnl = round(guard.pnl + profit, 2)
                icon = "🟢" if status == "won" else "🔴"
                print(f"  {icon} MOTOR: stake {stake:.2f} -> {status} ({profit:+.2f}) | "
                      f"sessão: {guard.pnl:+.2f}")
                if status == "won":
                    wins += 1
                else:
                    losses += 1
                    recovery_target = round(guard.pnl - profit, 2)  # nível pré-perda
                    mode = "RECUPERAÇÃO"
                    marti.reset()
                    print(f"  🛡️-> MARTI-ESCUDO até recuperar {recovery_target:+.2f}")
            else:  # RECUPERAÇÃO
                step = 0
                while True:
                    step += 1
                    available = round(start_balance + guard.pnl - 0.05, 2)
                    stake = round(min(marti.next_stake(), guard.headroom(), available), 2)
                    if stake < 0.35:
                        print(f"  🛑 margem insuficiente ({stake:.2f} < 0.35 mínimo)")
                        break
                    status, profit = await enter(client, args.symbol, ESCUDO.contract_type,
                                                 ESCUDO.barrier, stake, ESCUDO_MIN_RATIO,
                                                 f"marti[Escudo]@passo{step}", day)
                    if status == "skipped":
                        break
                    entries += 1
                    guard.pnl = round(guard.pnl + profit, 2)
                    cyc = marti.record(status == "won", stake)
                    icon = "🟢" if status == "won" else "🔴"
                    print(f"  {icon} ESCUDO passo {step}: stake {stake:.2f} -> {status} "
                          f"({profit:+.2f}) | sessão: {guard.pnl:+.2f}")
                    if cyc != 0.0:
                        cycles += 1
                        if cyc < 0:
                            red_cycles += 1
                        break
                if guard.done() is None and guard.pnl >= recovery_target:
                    mode = "MOTOR"
                    print(f"  ✅ Recuperação concluída ({guard.pnl:+.2f} >= {recovery_target:+.2f}) "
                          f"— volta ao MOTOR OverOne")
                elif guard.done() is None and marti.lost == 0 and mode == "RECUPERAÇÃO":
                    pass  # ciclo truncado por SL ou gate; continua a verificar
    finally:
        await client.close()

    stop = guard.done() or ("LIMITE" if guard.headroom() <= 0 else "FIM")
    print(f"\n  ===== RESUMO DA SESSÃO =====")
    print(f"  Entradas: {entries} ({wins}W/{losses}L no motor) | ciclos escudo: {cycles} "
          f"({red_cycles} vermelhos)")
    print(f"  PnL da sessão: {guard.pnl:+.2f} | término: {stop} | PnL do dia: {day['pnl']:+.2f}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except RealAccountError as e:
        print(f"\n  🛑 CONTA REAL DETETADA — PARADO:\n  {e}")
        sys.exit(2)
    except DerivRESTError as e:
        print(f"\n  ❌ Erro REST: {e}")
        sys.exit(1)
