"""
ETAPA 5 — Execução do Protocolo B+ na conta DEMO.

Uso:
  .venv/bin/python scripts/execute_demo.py --dry-run   # validação sem comprar
  .venv/bin/python scripts/execute_demo.py             # operação real (1 trade/dia)

Opções:
  --symbol R_100        símbolo (defeito: R_100)
  --min-payout 1.09     gate do Payout Sniper
  --stake-pct 0.002     stake como % do saldo (defeito 0.2%)
  --force               ignora o limite de 1 trade/dia (apenas para testes)
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

from core.executor import DigitTrader  # noqa: E402
from core.rest_api import DerivRESTError, RealAccountError  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default="R_100")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--stake", type=float, default=None,
                    help="stake fixo (defeito: RISK_BASE_STAKE do config/.env)")
    ap.add_argument("--min-payout-ratio", type=float, default=1.085,
                    help="gate Payout Sniper: mínimo de payout/ask")
    ap.add_argument("--trades-per-day", type=int, default=None,
                    help="limite de trades/dia (defeito: RISK_TRADES_PER_DAY)")
    ap.add_argument("--strategy", default=None,
                    help="estratégia: over1 | fade5 | under7 | differs | ... "
                         "(defeito: STRATEGY do config/.env)")
    ap.add_argument("--wait-min", type=float, default=0.0,
                    help="minutos à espera de sinal (para estratégias por evento)")
    ap.add_argument("--override-stops", action="store_true",
                    help="lote ordenado pelo Supervisor: ignora SL/TP e limite diários")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    load_dotenv(os.path.join(BASE_DIR, "config", ".env"))
    app_id = os.environ["DERIV_APP_ID"]
    token = os.environ["DERIV_TOKEN"]
    stake = args.stake if args.stake is not None else float(os.environ.get("RISK_BASE_STAKE", 1.0))
    tpd = args.trades_per_day if args.trades_per_day is not None else int(
        os.environ.get("RISK_TRADES_PER_DAY", 2))
    strategy = args.strategy or os.environ.get("STRATEGY", "over1")

    trader = DigitTrader(
        app_id=app_id, token=token, symbol=args.symbol, dry_run=args.dry_run,
        stake=stake, min_payout_ratio=args.min_payout_ratio,
        max_trades_per_day=tpd, strategy_name=strategy, wait_minutes=args.wait_min,
        override=args.override_stops,
    )
    if args.override_stops:
        print("  ⚠️  MODO OVERRIDE: guardas diárias ignoradas (lote ordenado pelo Supervisor)")

    print(f"  ETAPA 5 — Execução | símbolo: {args.symbol} | "
          f"modo: {'DRY-RUN' if args.dry_run else 'REAL (demo)'}")
    if args.force:
        trader._load_daily_state = lambda: {"date": "force", "trades": 0, "pnl": 0.0}

    try:
        result = asyncio.run(trader.run())
    except RealAccountError as e:
        print(f"\n  🛑 CONTA REAL DETETADA — TUDO PARADO:\n  {e}")
        return 2
    except DerivRESTError as e:
        print(f"\n  ❌ Erro REST: {e}")
        return 1

    print(f"\n  {'='*58}")
    print(f"  RESULTADO: {result.status.upper()}")
    print(f"  {'='*58}")
    print(f"  Contrato : {result.contract_type} barrier={result.barrier}")
    print(f"  Stake    : {result.stake:.2f} | ask {result.ask_price:.2f} | "
          f"payout {result.payout:.2f} | EV {result.ev_pct:+.2f}%")
    print(f"  Contract : {result.contract_id}")
    print(f"  Lucro    : {result.profit:+.2f}")
    if result.balance_after is not None:
        print(f"  Saldo    : {result.balance_after:.2f}")
    print(f"  Nota     : {result.note}")
    print(f"  💾 logs/trades_YYYY-MM-DD.csv atualizado (CSV por dia)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
