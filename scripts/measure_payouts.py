"""
ETAPA 4.2 — Medição de payouts REAIS dos contratos de Dígitos (conta DEMO).

Usa o fluxo seguro: REST (conta demo) -> OTP -> WS /ws/demo -> proposal.
Calcula para cada contrato/barrier:
  - ask_price (custo), payout (prémio), lucro %
  - P(vitória) teórica (dígitos uniformes)
  - EV real (%): (P * payout / ask_price - 1) * 100

Saída: data/payouts_<SIMBOLO>.json + tabela no ecrã.

Uso: .venv/bin/python scripts/measure_payouts.py [SIMBOLO]
"""
from __future__ import annotations

import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

from core.rest_api import DerivREST, DerivRESTError, RealAccountError  # noqa: E402
from core.deriv_client import DerivClient, DerivAPIError  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, "config", ".env")
STAKE = 1.0


def win_prob(contract_type: str, barrier) -> float:
    b = int(barrier) if barrier is not None else None
    if contract_type == "DIGITEVEN":
        return 0.5
    if contract_type == "DIGITODD":
        return 0.5
    if contract_type == "DIGITMATCH":
        return 0.1
    if contract_type == "DIGITDIFF":
        return 0.9
    if contract_type == "DIGITOVER":
        return (9 - b) / 10
    if contract_type == "DIGITUNDER":
        return b / 10
    raise ValueError(contract_type)


def build_targets() -> list[tuple[str, object]]:
    t: list[tuple[str, object]] = [("DIGITEVEN", None), ("DIGITODD", None)]
    for b in range(10):
        t.append(("DIGITMATCH", b))
        t.append(("DIGITDIFF", b))
    for b in range(10):
        t.append(("DIGITOVER", b))
        t.append(("DIGITUNDER", b))
    return t


async def main() -> None:
    symbol = sys.argv[1] if len(sys.argv) > 1 else "R_100"
    load_dotenv(ENV_PATH)
    app_id = os.environ["DERIV_APP_ID"]
    token = os.environ["DERIV_TOKEN"]

    print(f"  ETAPA 4.2 — Medição de payouts reais | símbolo: {symbol} | stake: {STAKE}")

    rest = DerivREST(app_id=app_id, token=token)
    demo = rest.get_demo_account()
    ws_url = rest.get_demo_ws_url(demo["account_id"])
    print(f"  ✅ Conta DEMO {demo['account_id']} | canal /ws/demo validado")

    client = DerivClient(ws_url=ws_url)
    await client.connect()
    results = []
    try:
        for ct, barrier in build_targets():
            try:
                resp = await client.proposal(
                    contract_type=ct, amount=STAKE, symbol=symbol,
                    barrier=None if barrier is None else str(barrier),
                )
                p = resp.get("proposal", {})
                ask = float(p.get("ask_price", 0) or 0)
                payout = float(p.get("payout", 0) or 0)
                if ask <= 0:
                    continue
                wp = win_prob(ct, barrier)
                ev = (wp * payout / ask - 1) * 100
                results.append({
                    "contract_type": ct,
                    "barrier": barrier,
                    "ask_price": ask,
                    "payout": payout,
                    "profit_pct": (payout / ask - 1) * 100,
                    "win_prob_theory": wp,
                    "ev_pct": ev,
                })
            except DerivAPIError as e:
                results.append({"contract_type": ct, "barrier": barrier, "error": str(e)})
    finally:
        await client.close()

    ok = [r for r in results if "ev_pct" in r]
    ok.sort(key=lambda r: -r["ev_pct"])

    print(f"\n  {'Contrato':<13}{'B':<3}{'Custo':<8}{'Payout':<9}{'Lucro%':<9}"
          f"{'P(vit)':<8}{'EV %':<8}")
    print(f"  {'-'*12} {'-'*2} {'-'*7} {'-'*8} {'-'*8} {'-'*7} {'-'*7}")
    for r in ok:
        b = r["barrier"] if r["barrier"] is not None else "-"
        print(f"  {r['contract_type']:<13}{b:<3}{r['ask_price']:<8.2f}{r['payout']:<9.2f}"
              f"{r['profit_pct']:<9.1f}{r['win_prob_theory']:<8.2f}{r['ev_pct']:>7.2f}%")
    errs = [r for r in results if "error" in r]
    if errs:
        print(f"\n  ({len(errs)} combinações inválidas ignoradas — ex.: "
              f"{errs[0]['contract_type']} barrier {errs[0]['barrier']})")

    path = os.path.join(BASE_DIR, "data", f"payouts_{symbol}.json")
    with open(path, "w") as f:
        json.dump({"symbol": symbol, "stake": STAKE, "results": results}, f, indent=2)
    print(f"\n  💾 Guardado: data/payouts_{symbol}.json")

    if ok:
        best = ok[0]
        print(f"\n  🏆 MELHOR EV: {best['contract_type']} barrier {best['barrier']} "
              f"(EV {best['ev_pct']:+.2f}%, payout {best['payout']:.2f} por {best['ask_price']:.2f})")
        top5 = ok[:5]
        print("  Top 5 por EV:")
        for r in top5:
            print(f"    - {r['contract_type']} b={r['barrier']}: EV {r['ev_pct']:+.2f}% "
                  f"(lucro {r['profit_pct']:.1f}% por vitória)")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except RealAccountError as e:
        print(f"\n  🛑 CONTA REAL DETETADA — PARADO:\n  {e}")
        sys.exit(2)
    except DerivRESTError as e:
        print(f"\n  ❌ Erro REST: {e}")
        sys.exit(1)
