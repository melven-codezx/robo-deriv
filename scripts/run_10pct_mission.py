#!/usr/bin/env python3
"""Missão 10% compounding — rondas autónomas até +29.67 USD de lucro (2026-12-03).

Modelo do user:
  · Cada ronda: scanner catálogador -> melhor par -> TP = 10% do saldo NO INÍCIO da ronda
  · TP atingido -> nova ronda automática (scanner novo, saldo novo, TP novo)
  · SL -20.00 fixo por ronda (ESCOLHA DO USER, com ressalva registada)
  · APÓS SL: MISSÃO PARA (regra do user)
  · Fim: lucro acumulado >= +29.67 (saldo 19.09 -> 48.76) ou paragem acima
Stake fixo 0.40 · gales 4 · 1 tique · APENAS conta DEMO.
"""
import asyncio
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, "config", ".env"))

from core.rest_api import DerivREST
from core.deriv_client import DerivClient, DerivAPIError
from core.scanner import scan_symbols

TARGET_PROFIT = 29.67
SL_FIXO = -20.0
STAKE = 0.40
MIN_BALANCE = 0.40
LOG = os.path.join(ROOT, "logs", "mission_10pct_2026-12-03.md")


class Retry:
    def __init__(self, c):
        self.c = c

    async def _r(self, name, *a, **k):
        for i in range(6):
            try:
                return await getattr(self.c, name)(*a, **k)
            except DerivAPIError as e:
                if "RateLimit" in str(e) or "Timeout" in str(e):
                    await asyncio.sleep(5 * (i + 1))
                    continue
                raise
        raise RuntimeError("limite persistente")

    async def proposal(self, *a, **k):
        return await self._r("proposal", *a, **k)

    async def ticks_history(self, *a, **k):
        return await self._r("ticks_history", *a, **k)

    async def send(self, *a, **k):
        return await self._r("send", *a, **k)


def log_line(msg):
    ts = datetime.now().strftime("%H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{ts}] {msg}\n")
    except OSError:
        pass


async def get_balance(rest):
    return float(rest.get_demo_account()["balance"])


async def pick_symbol(rest):
    last_err = None
    for tentativa in range(3):
        c = DerivClient(ws_url=rest.get_demo_ws_url(
            rest.get_demo_account()["account_id"]))
        try:
            await c.connect()
            rows = await scan_symbols(Retry(c), ticks=200)
        except Exception as e:  # noqa: BLE001 — scanner instável não mata a missão
            last_err = e
            await asyncio.sleep(10 * (tentativa + 1))
            continue
        finally:
            try:
                await c.close()
            except Exception:  # noqa: BLE001
                pass
        elig = [r for r in rows if r.get("ok")]
        if elig:
            b = elig[0]
            return b["symbol"], b
        return "R_100", None
    log_line(f"⚠️ scanner falhou ({last_err}) — fallback R_100")
    return "R_100", None


async def run_round(n, symbol, tp):
    log_line(f"🚀 RONDA {n} — {symbol} | TP +{tp:.2f} (10% do saldo) | "
             f"SL {SL_FIXO:.2f} | stake {STAKE:.2f}")
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONPATH"] = ROOT + os.pathsep + env.get("PYTHONPATH", "")
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-u", "scripts/execute_hybrid.py",
        "--tp", f"{tp:.2f}", "--sl", f"{SL_FIXO:.2f}",
        "--flat-stake", f"{STAKE:.2f}", "--symbol", symbol,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env=env,
    )
    pnl, end = None, None
    assert proc.stdout is not None
    async for raw in proc.stdout:
        line = raw.decode(errors="replace").rstrip("\n")
        print(line, flush=True)
        if "PnL da sessão:" in line and "término:" in line:
            try:
                pnl = float(line.split("PnL da sessão:")[1].split("|")[0].strip())
            except (ValueError, IndexError):
                pass
            try:
                end = line.split("término:")[1].split("|")[0].strip()
            except IndexError:
                pass
    rc = await proc.wait()
    return pnl, end, rc


async def main():
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    d = rest.get_demo_account()
    loginid = str(d.get("loginid") or d.get("account_id", ""))
    if loginid.upper().startswith("CR"):
        raise SystemExit(f"🚨 loginid {loginid} parece conta REAL — BLOQUEADO")

    start_balance = float(d["balance"])
    log_line("=" * 64)
    log_line(f"🎯 MISSÃO 10% COMPOUNDING — banca {start_balance:.2f} -> alvo lucro "
             f"+{TARGET_PROFIT:.2f} (saldo {start_balance + TARGET_PROFIT:.2f})")
    log_line(f"   TP 10%/ronda (compounding) | SL {SL_FIXO:.2f} fixo | "
             f"stake {STAKE:.2f} | APÓS SL: MISSÃO PARA | conta DEMO {loginid}")
    log_line("=" * 64)

    n, done = 0, False
    while True:
        balance = await get_balance(rest)
        profit = round(balance - start_balance, 2)
        if profit >= TARGET_PROFIT:
            log_line(f"🏁 MISSÃO CONCLUÍDA — lucro +{profit:.2f} >= +{TARGET_PROFIT:.2f} "
                     f"| saldo final {balance:.2f}")
            done = True
            break
        if balance < MIN_BALANCE:
            log_line(f"🛑 MISSÃO TERMINADA — banca {balance:.2f} abaixo do mínimo "
                     f"operacional ({MIN_BALANCE:.2f})")
            break

        n += 1
        tp = round(balance * 0.10, 2)
        symbol, row = await pick_symbol(rest)
        extra = f" (score {row['score']:+.4f})" if row else " (fallback)"
        log_line(f"— scanner ronda {n}: melhor par {symbol}{extra} | saldo {balance:.2f} "
                 f"| lucro missão {profit:+.2f}")

        pnl, end, rc = await run_round(n, symbol, tp)
        log_line(f"⟵ RONDA {n} terminada: PnL {pnl} | término: {end} | rc {rc}")

        if end != "TP":
            log_line("🛑 MISSÃO TERMINADA — ronda não fechou em TP "
                     "(regra do user: parar após SL/paragem)")
            break

        await asyncio.sleep(3)

    balance = await get_balance(rest)
    profit = round(balance - start_balance, 2)
    log_line(f"📊 FIM DA MISSÃO — saldo {balance:.2f} | lucro missão {profit:+.2f} "
             f"| rondas executadas: {n}")
    log_line(f"🏁 PROCESSO DA MISSÃO TERMINADO "
             f"({'ALVO ATINGIDO' if done else 'PARAGEM'})")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
