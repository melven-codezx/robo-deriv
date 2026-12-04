"""
scripts/challenge_match.py — DESAFIO DIGITMATCH (all-in menos 20).

Regra do desafio (autorizado pelo user):
  - Cada RONDA all-in DIGITMATCH (1 tique) = banca atual - 20 USD (reserva fixa).
  - Limite da plataforma: payout máx 10.000/contrato -> o all-in é dividido em
    K contratos no MESMO dígito, disparados em paralelo (assentam no mesmo tique:
    ou ganham todos ou perdem todos).
  - Ganho total -> continua; QUALQUER perda -> desafio termina
    (se todos perderem: banca final = 12.00 exatos).
  - Conta DEMO apenas. EV ≈ 0.10 * rácio - 1 ≈ -10.7% por ronda — entretenimento.

Uso:
  .venv/bin/python scripts/challenge_match.py --scan            # cotações por símbolo
  .venv/bin/python scripts/challenge_match.py --probe           # plano do split, sem comprar
  .venv/bin/python scripts/challenge_match.py --symbol R_25     # 1 ronda real
  .venv/bin/python scripts/challenge_match.py --symbol R_25 --loop  # até à 1.ª perda
"""
from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

from core.deriv_client import DerivAPIError, DerivClient  # noqa: E402
from core.rest_api import DerivREST, RealAccountError  # noqa: E402
from core.scanner import last_digit  # noqa: E402
from core.trade_log import log_trade  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESERVA = 12.0
WIN_PROB = 0.10  # DIGITMATCH: acertar o dígito exato
MAX_PAYOUT = 10000.0  # limite da plataforma por contrato
MAX_AGG_PAYOUT = 50000.0  # limite agregado de payouts em aberto
SAFETY = 0.99  # margem de segurança sob os limites (9.900/contrato · 49.500 agregado)
MIN_STAKE = 0.35
SCAN_SYMBOLS = ["R_10", "R_25", "R_50", "R_75", "R_100", "1HZ75V", "1HZ90V"]


class Retry:
    """Envolve DerivClient: retry em RateLimit/RequestTimeout + reconexão (OTP novo) em quedas."""

    def __init__(self, rest: DerivREST, account_id: str):
        self.rest = rest
        self.account_id = account_id
        self.c: DerivClient | None = None

    async def _get(self) -> DerivClient:
        if self.c is None:
            ws_url = self.rest.get_demo_ws_url(self.account_id)
            c = DerivClient(ws_url=ws_url)
            await c.connect()
            self.c = c
        return self.c

    async def _r(self, name: str, *a, **k):
        last = None
        for i in range(8):
            try:
                c = await self._get()
                return await getattr(c, name)(*a, **k)
            except DerivAPIError as e:
                s = str(e)
                if "RateLimit" in s or "Timeout" in s:
                    wait = 5 * (i + 1)
                    print(f"    ⏳ limite ({name}) — pausa {wait}s...")
                    await asyncio.sleep(wait)
                    last = e
                    continue
                raise
            except (OSError, EOFError, asyncio.TimeoutError) as e:
                last = e
                print(f"    🔌 ligação caiu ({type(e).__name__}) — a reconectar ({i + 1}/8)...")
                try:
                    if self.c:
                        await self.c.close()
                except Exception:
                    pass
                self.c = None
                await asyncio.sleep(2 * (i + 1))
        raise DerivAPIError(f"instável em {name}: {last}")

    async def send(self, *a, **k): return await self._r("send", *a, **k)
    async def proposal(self, *a, **k): return await self._r("proposal", *a, **k)
    async def buy(self, *a, **k): return await self._r("buy", *a, **k)
    async def proposal_open_contract(self, *a, **k): return await self._r("proposal_open_contract", *a, **k)
    async def ticks_history(self, *a, **k): return await self._r("ticks_history", *a, **k)

    async def close(self):
        if self.c:
            await self.c.close()
        self.c = None


async def quote(client: DerivClient, symbol: str, stake: float, digit: int) -> tuple[dict, str]:
    """Proposal DIGITMATCH com barrier=digit (fallback sem barrier se a API aceitar)."""
    try:
        resp = await client.proposal("DIGITMATCH", stake, symbol, barrier=str(digit),
                                     duration=1, duration_unit="t")
        return resp.get("proposal", {}), "com barrier"
    except DerivAPIError as e:
        msg = str(e)
        if "arrier" in msg or "InputValidation" in msg or "MissingRequiredDigit" in msg:
            resp = await client.proposal("DIGITMATCH", stake, symbol,
                                         duration=1, duration_unit="t")
            return resp.get("proposal", {}), "sem barrier"
        raise


async def hot_digit(client: DerivClient, symbol: str, count: int = 25) -> int:
    h = await client.ticks_history(symbol, count=count)
    digits = [d for d in (last_digit(p) for p in h.get("history", {}).get("prices", []))
              if d is not None]
    return max(set(digits), key=lambda d: (digits.count(d), -d))


def plan_split(total: float, max_stake: float) -> list[float]:
    stakes, restante = [], round(total, 2)
    while restante > 0:
        s = round(min(restante, max_stake), 2)
        if s < MIN_STAKE and stakes:
            stakes[-1] = round(stakes[-1] + s, 2)
            break
        stakes.append(s)
        restante = round(restante - s, 2)
    return stakes


async def round_trade(client: DerivClient, symbol: str, digit: int,
                      total_stake: float) -> tuple[list[dict], float]:
    """Uma ronda all-in. Devolve (rows CSV, lucro líquido da ronda)."""
    prop1, modo = await quote(client, symbol, 1.00, digit)
    ratio = float(prop1.get("payout", 0)) / float(prop1.get("ask_price", 1) or 1)
    max_ctr = math.floor((MAX_PAYOUT * SAFETY / ratio) * 100) / 100
    round_cap = math.floor((MAX_AGG_PAYOUT * SAFETY / ratio) * 100) / 100
    total = round(min(total_stake, round_cap), 2)
    stakes = plan_split(total, max_ctr)
    print(f"  📎 ronda {total:.2f} = {len(stakes)} contrato(s) ≤{max_ctr:.2f} · "
          f"rácio {ratio:.3f} · EV {100 * (WIN_PROB * ratio - 1):+.1f}%")

    async def one(idx: int, stake: float) -> dict:
        await asyncio.sleep(0.25 * idx)  # escalonar: não estourar o rate limit
        resp = await client.proposal("DIGITMATCH", stake, symbol, barrier=str(digit),
                                     duration=1, duration_unit="t")
        p = resp.get("proposal", {})
        ask = float(p.get("ask_price", 0))
        try:
            b = await client.buy(p.get("id"), ask)
        except DerivAPIError as e:
            print(f"    ⚠️ buy {ask:.2f} rejeitado: {str(e)[:70]}")
            return {"cid": "", "ask": ask, "payout": float(p.get("payout", 0)),
                    "exp": p.get("date_expiry"), "modo": modo, "status": "rejected",
                    "profit": 0.0}
        return {"cid": str(b.get("buy", {}).get("contract_id", "")),
                "ask": ask, "payout": float(p.get("payout", 0)),
                "exp": p.get("date_expiry"), "modo": modo}

    results = await asyncio.gather(*[one(i, s) for i, s in enumerate(stakes)])
    bought = [r for r in results if r.get("status") != "rejected"]
    rejected = [r for r in results if r.get("status") == "rejected"]
    if rejected:
        print(f"  ⚠️ {len(rejected)} contrato(s) não comprados (limites da plataforma)")
    exps = {r["exp"] for r in bought}
    print(f"  ⏱ tique(s) de assentamento: {len(exps)} "
          f"{'✓ mesmo tique' if len(exps) == 1 else '⚠️ tiques diferentes'}")

    async def settle(r: dict) -> dict:
        status, profit = "open", 0.0
        waited = 0
        while waited < 150:
            await asyncio.sleep(2)
            waited += 2
            poc = await client.proposal_open_contract(int(r["cid"]))
            c = poc.get("proposal_open_contract", {})
            status = str(c.get("status", ""))
            if status in ("won", "lost"):
                profit = float(c.get("profit", 0) or 0)
                break
        r.update({"status": status, "profit": profit})
        return r

    for r in bought:
        await settle(r)  # sequencial: menos pressão no rate limit
    results = bought + rejected
    rows, net = [], 0.0
    for i, r in enumerate(results, 1):
        icon = "🟢" if r["status"] == "won" else "🔴"
        print(f"    {icon} {i}/{len(results)} stake {r['ask']:.2f} -> {r['status']} "
              f"({r['profit']:+.2f})")
        net = round(net + r["profit"], 2)
        rows.append({"timestamp": datetime.now(timezone.utc).isoformat(),
                     "symbol": symbol, "contract_type": "DIGITMATCH",
                     "barrier": str(digit), "stake": r["ask"], "ask_price": r["ask"],
                     "payout": r["payout"], "ev_pct": (WIN_PROB * ratio - 1) * 100,
                     "contract_id": r["cid"], "status": r["status"],
                     "profit": r["profit"], "balance_after": None,
                     "note": f"desafio[match] ronda split {i}/{len(results)}"})
    return rows, net


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="R_25")
    ap.add_argument("--digit", type=int, default=None,
                    help="dígito a acertar (default: mais quente de 25 ticks)")
    ap.add_argument("--scan", action="store_true", help="só cotações DIGITMATCH por símbolo")
    ap.add_argument("--probe", action="store_true", help="plano do split da ronda real, sem comprar")
    ap.add_argument("--loop", action="store_true",
                    help="correr rondas até a banca ficar em 12.00 (rumo à ruína)")
    ap.add_argument("--max-rounds", type=int, default=500,
                    help="teto de rondas por invocação (default 500)")
    args = ap.parse_args()

    load_dotenv(os.path.join(BASE_DIR, "config", ".env"))
    rest = DerivREST(os.environ["DERIV_APP_ID"], os.environ["DERIV_TOKEN"])
    demo = rest.get_demo_account()
    if str(demo.get("account_type", "")).lower() != "demo":
        print("🛑 conta não-demo — abortado"); return 2
    client = Retry(rest, demo["account_id"])
    try:
        if args.scan:
            print("  COTAÇÕES DIGITMATCH (stake 1.00 · 1 tique · barrier 0):")
            for s in SCAN_SYMBOLS:
                try:
                    prop, _ = await quote(client, s, 1.00, 0)
                    ask = float(prop.get("ask_price", 0)); payout = float(prop.get("payout", 0))
                    r = payout / ask if ask else 0
                    print(f"    {s:<8} ask {ask:.2f} -> payout {payout:.2f}  rácio {r:.3f}  "
                          f"EV {100 * (WIN_PROB * r - 1):+.1f}%")
                except Exception as e:
                    print(f"    {s:<8} erro: {str(e)[:60]}")
            return 0

        bal = await client.send({"balance": 1})
        b = bal.get("balance", {})
        loginid = str(b.get("loginid", ""))
        if loginid.upper().startswith("CR"):
            raise RealAccountError(f"loginid {loginid} parece conta REAL — BLOQUEADO")
        balance = float(b.get("balance", 0))
        stake = round(balance - RESERVA, 2)
        print(f"  💰 banca {balance:.2f} {b.get('currency')} | reserva {RESERVA:.2f} | "
              f"all-in {stake:.2f}")
        if stake <= 0:
            print("  🏁 DESAFIO JÁ TERMINADO (banca <= 20)."); return 0

        digit = args.digit if args.digit is not None else await hot_digit(client, args.symbol)
        print(f"  🎯 dígito escolhido: {digit} (mais quente de 25 ticks)")

        if args.probe:
            prop1, _ = await quote(client, args.symbol, 1.00, digit)
            ratio = float(prop1.get("payout", 0)) / float(prop1.get("ask_price", 1) or 1)
            max_ctr = math.floor((MAX_PAYOUT * SAFETY / ratio) * 100) / 100
            round_cap = math.floor((MAX_AGG_PAYOUT * SAFETY / ratio) * 100) / 100
            total = round(min(stake, round_cap), 2)
            stakes = plan_split(total, max_ctr)
            print(f"  📎 PLANO (sem comprar): ronda {total:.2f} = {len(stakes)} contrato(s) "
                  f"≤{max_ctr:.2f} · rácio {ratio:.3f} · "
                  f"EV {100 * (WIN_PROB * ratio - 1):+.1f}%")
            return 0

        rounds = empty = 0
        while True:
            rounds += 1
            rows, net = await round_trade(client, args.symbol, digit, stake)
            bought = sum(1 for r in rows if r.get("status") != "rejected")
            if bought == 0:
                empty += 1
                print(f"  ⚠️ ronda vazia ({empty}/3) — limites da plataforma")
                if empty >= 3:
                    print("  🛑 3 rondas vazias seguidas — a parar para análise."); return 1
                continue
            empty = 0
            bal2 = await client.send({"balance": 1})
            balance_after = float(bal2.get("balance", {}).get("balance", 0))
            for row in rows:
                row["balance_after"] = balance_after
                log_trade(row)
            icon = "🔴" if net < 0 else ("🟡" if net == 0 else "🟢")
            print(f"  {icon} RONDA {rounds}: {net:+.2f} | banca agora: {balance_after:.2f}")
            stake = round(balance_after - RESERVA, 2)
            if stake < MIN_STAKE:
                print(f"\n  🏁 DESAFIO TERMINADO — banca final: {balance_after:.2f} "
                      f"(alvo: {RESERVA:.2f}) em {rounds} rondas")
                return 0
            if not args.loop:
                return 0
            if rounds >= args.max_rounds:
                print(f"\n  ⏹ teto de {args.max_rounds} rondas — banca atual "
                      f"{balance_after:.2f} (continua noutro processo)")
                return 0
            digit = await hot_digit(client, args.symbol)
            print(f"  🎯 nova ronda · dígito {digit} · all-in {stake:.2f}")
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except RealAccountError as e:
        print(f"\n  🛑 CONTA REAL DETETADA — PARADO: {e}"); sys.exit(2)
    except DerivAPIError as e:
        print(f"\n  ❌ API: {e}"); sys.exit(1)
