"""
scripts/execute_marti.py — MARTI-ESCUDO na conta DEMO (ciclos completos).

MODOS:
  --cycles N        N ciclos
  --until-target    ciclos até TP/SL DIÁRIOS
  --session         SESSÃO com TP/SL próprios (--tp / --sl), PnL da sessão
                    começa em 0. SL RÍGIDO: stakes são cortados para nunca
                    ultrapassar o SL (respeitado ao cêntimo).

SEGURANÇA: conta DEMO em 3 camadas, Payout Sniper, SL rígido em modo sessão.

Uso:
  .venv/bin/python scripts/execute_marti.py --session --tp 1.5 --sl -10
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

from core.deriv_client import DerivClient  # noqa: E402
from core.marti import MartiConfig, MartiEscudo  # noqa: E402
from core.rest_api import DerivREST, DerivRESTError, RealAccountError  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TRADES_LOG = os.path.join(BASE_DIR, "logs", "trades.csv")
DAILY_STATE = os.path.join(BASE_DIR, "data", "daily_state.json")

# Payouts REAIS medidos (2026-11-28): UNDER6/OVER3 -> rácio 1.613
CFG = MartiConfig(
    name="MartiEscudo60",
    contract_type="DIGITUNDER",
    barrier="6",
    win_prob=0.60,
    profit_factor=0.613,
    base_stake=1.00,
    recovery=0.75,
    max_depth=4,
    max_stake=25.0,
)
MIN_RATIO = 1.55
WIN_PROB_FN = {"DIGITUNDER": lambda b: int(b) / 10, "DIGITOVER": lambda b: (9 - int(b)) / 10}


def log_trade(row: dict) -> None:
    os.makedirs(os.path.dirname(TRADES_LOG), exist_ok=True)
    new = not os.path.exists(TRADES_LOG)
    with open(TRADES_LOG, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(list(row.keys()))
        w.writerow(list(row.values()))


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
    """SL rígido: o stake é cortado para nunca ultrapassar o floor."""

    def __init__(self, sl: float, tp: float, enabled: bool):
        self.sl = sl
        self.tp = tp
        self.enabled = enabled
        self.pnl = 0.0

    def headroom(self) -> float:
        return round(self.pnl - self.sl, 2)

    def done(self) -> str | None:
        if not self.enabled:
            return None
        if self.pnl >= self.tp:
            return "TP"
        if self.pnl <= self.sl:
            return "SL"
        return None

    def cap_stake(self, stake: float) -> float:
        if not self.enabled:
            return stake
        return round(min(stake, self.headroom()), 2)


async def run_cycle(client: DerivClient, marti: MartiEscudo, symbol: str,
                    dry_run: bool, guard: SessionGuard) -> float:
    step = 0
    while True:
        step += 1
        stake = guard.cap_stake(marti.next_stake())
        if guard.enabled and stake <= 0:
            print(f"    🛑 SL da sessão atingido entre passos — ciclo truncado")
            realized = round(-marti.lost, 2)   # perdas já realizadas do ciclo truncado
            marti.reset()
            return realized

        resp = await client.proposal(CFG.contract_type, stake, symbol, barrier=CFG.barrier)
        prop = resp.get("proposal", {})
        ask = float(prop.get("ask_price", 0))
        payout = float(prop.get("payout", 0))
        ratio = payout / ask if ask else 0
        wp = WIN_PROB_FN[CFG.contract_type](CFG.barrier)
        ev = (wp * ratio - 1) * 100
        now = datetime.now(timezone.utc).isoformat()

        if ratio < MIN_RATIO:
            log_trade({"timestamp": now, "symbol": symbol, "contract_type": CFG.contract_type,
                       "barrier": CFG.barrier, "stake": stake, "ask_price": ask,
                       "payout": payout, "ev_pct": ev, "contract_id": "-",
                       "status": "skipped", "profit": 0.0, "balance_after": None,
                       "note": f"marti@passo{step}: Payout Sniper (rácio {ratio:.3f})"})
            print(f"    🛡️ Payout Sniper bloqueou (rácio {ratio:.3f}) — ciclo abortado")
            realized = round(-marti.lost, 2)   # perdas já realizadas do ciclo truncado
            marti.reset()
            return realized

        if dry_run:
            log_trade({"timestamp": now, "symbol": symbol, "contract_type": CFG.contract_type,
                       "barrier": CFG.barrier, "stake": stake, "ask_price": ask,
                       "payout": payout, "ev_pct": ev, "contract_id": "-",
                       "status": "dry_run", "profit": 0.0, "balance_after": None,
                       "note": f"marti@passo{step}: DRY-RUN"})
            print(f"    [DRY-RUN] passo {step}: stake {stake:.2f} | rácio {ratio:.3f} | EV {ev:+.2f}%")
            return 0.0

        buy = await client.buy(prop.get("id"), ask)
        cid = str(buy.get("buy", {}).get("contract_id", ""))
        status, profit = "open", 0.0
        for _ in range(90):
            await asyncio.sleep(1)
            poc = await client.proposal_open_contract(int(cid))
            c = poc.get("proposal_open_contract", {})
            status = str(c.get("status", ""))
            if status in ("won", "lost"):
                profit = float(c.get("profit", 0) or 0)
                break

        cyc = marti.record(status == "won", stake)
        guard.pnl = round(guard.pnl + profit, 2)
        log_trade({"timestamp": now, "symbol": symbol, "contract_type": CFG.contract_type,
                   "barrier": CFG.barrier, "stake": stake, "ask_price": ask,
                   "payout": payout, "ev_pct": ev, "contract_id": cid,
                   "status": status, "profit": profit, "balance_after": None,
                   "note": f"marti@passo{step}"
                           f"{' [ciclo VERDE]' if cyc > 0 else (' [ciclo VERMELHO]' if cyc < 0 else '')}"})
        icon = "🟢" if status == "won" else "🔴"
        print(f"    {icon} passo {step}: stake {stake:.2f} -> {status} ({profit:+.2f}) | "
              f"sessão: {guard.pnl:+.2f}")
        if cyc != 0.0:
            return cyc


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", type=int, default=1)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--until-target", action="store_true")
    ap.add_argument("--session", action="store_true",
                    help="sessão com TP/SL próprios; SL rígido (stakes cortados)")
    ap.add_argument("--tp", type=float, default=1.50)
    ap.add_argument("--sl", type=float, default=-10.0)
    ap.add_argument("--symbol", default="R_100")
    ap.add_argument("--day-tp", type=float, default=5.0)
    ap.add_argument("--day-sl", type=float, default=-25.0)
    args = ap.parse_args()

    load_dotenv(os.path.join(BASE_DIR, "config", ".env"))
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    guard = SessionGuard(args.sl, args.tp, args.session)

    mode = ("SESSÃO TP +%.2f / SL %.2f (SL rígido)" % (args.tp, args.sl)) if args.session \
        else ("ciclos até alvo diário" if args.until_target else f"{args.cycles} ciclo(s)")
    print(f"  MARTI-ESCUDO60 | {args.symbol} | {mode} | "
          f"modo: {'DRY-RUN' if args.dry_run else 'REAL (demo)'}")
    print(f"  Escada: 1.00 -> 2.85 -> 7.50 -> 19.74 | stake base: 1.00 | "
          f"exposição máx/ciclo: {MartiEscudo(CFG).max_exposure:.2f}")

    demo = rest.get_demo_account()
    ws_url = rest.get_demo_ws_url(demo["account_id"])
    day = load_day()
    print(f"  Conta DEMO {demo['account_id']} | PnL do dia: {day['pnl']:+.2f}")

    client = DerivClient(ws_url=ws_url)
    await client.connect()
    marti = MartiEscudo(CFG)
    direction_flip = False
    done = 0
    try:
        bal = await client.send({"balance": 1})
        loginid = str(bal.get("balance", {}).get("loginid", ""))
        if loginid.upper().startswith("CR"):
            raise RealAccountError(f"loginid {loginid} parece conta REAL — BLOQUEADO")

        while True:
            stop = guard.done()
            if stop == "TP":
                print(f"\n  🎯 TP DA SESSÃO ATINGIDO: {guard.pnl:+.2f} >= +{args.tp:.2f}")
                break
            if stop == "SL":
                print(f"\n  🛑 SL DA SESSÃO ATINGIDO: {guard.pnl:+.2f} <= {args.sl:.2f}")
                break
            if not args.session:
                if day["pnl"] <= args.day_sl and not args.dry_run:
                    print(f"\n  🛑 SL DIÁRIO ({day['pnl']:+.2f}) — sem novos ciclos")
                    break
                if day["pnl"] >= args.day_tp and not args.dry_run:
                    print(f"\n  🎯 TP DIÁRIO ({day['pnl']:+.2f}) — dia concluído!")
                    break
                if not args.until_target and done >= args.cycles:
                    break

            done += 1
            print(f"\n  ===== CICLO {done} =====")
            cyc = await run_cycle(client, marti, args.symbol, args.dry_run, guard)
            if not args.dry_run:
                day["pnl"] = round(day["pnl"] + cyc, 2)
                day["trades"] += 1
                save_day(day)
                if cyc > 0:
                    print(f"  ✅ CICLO VERDE: {cyc:+.2f} | sessão: {guard.pnl:+.2f} | dia: {day['pnl']:+.2f}")
                    direction_flip = False
                elif cyc < 0:
                    print(f"  ❌ CICLO VERMELHO: {cyc:+.2f} | sessão: {guard.pnl:+.2f} | dia: {day['pnl']:+.2f}")
                    direction_flip = not direction_flip
                    CFG.contract_type, CFG.barrier = ("DIGITOVER", "3") if direction_flip \
                        else ("DIGITUNDER", "6")
                    print(f"  🔄 Contra-rotação: {CFG.contract_type} {CFG.barrier}")
                else:
                    print(f"  ⏸️  Ciclo truncado (SL da sessão) | sessão: {guard.pnl:+.2f}")
            if args.dry_run:
                break
    finally:
        await client.close()

    if args.dry_run:
        print(f"\n  ✅ DRY-RUN concluído")
    else:
        print(f"\n  ===== RESUMO DA SESSÃO =====")
        print(f"  Ciclos: {done} | PnL da sessão: {guard.pnl:+.2f} | "
              f"TP +{args.tp:.2f} / SL {args.sl:.2f} | PnL do dia: {day['pnl']:+.2f}")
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
