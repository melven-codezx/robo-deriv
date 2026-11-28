"""
ETAPA 3 — Configuração e validação da CONTA DEMO (Deriv).

Fluxo (API atual — https://developers.deriv.com/docs/options/):
  1. Ler credenciais de config/.env (DERIV_APP_ID, DERIV_TOKEN)
  2. GET  /trading/v1/options/accounts            -> listar contas
  3. Selecionar APENAS conta demo (account_type == "demo", status == "active")
  4. POST /trading/v1/options/accounts/{id}/otp   -> URL WS /ws/demo com OTP (120 s)
  5. Ligar ao WebSocket demo e confirmar SALDO
  6. Smoke test de ticks no canal demo

SEGURANÇA (regras absolutas):
  - Contas REAIS são rejeitadas e o processo ABORTA (RealAccountError).
  - A URL WebSocket tem de ser /ws/demo — /ws/real bloqueia tudo.
  - O token NUNCA é impresso no ecrã nem guardado em logs.

Uso:  .venv/bin/python scripts/setup_account.py
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv  # noqa: E402

from core.rest_api import DerivREST, DerivRESTError, RealAccountError  # noqa: E402
from core.deriv_client import DerivClient  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(BASE_DIR, "config", ".env")
SESSION_PATH = os.path.join(BASE_DIR, "data", "session.json")


def sep(title: str) -> None:
    print(f"\n{'=' * 62}\n  {title}\n{'=' * 62}")


def mask(value: str, keep: int = 4) -> str:
    s = str(value)
    return s[:keep] + "…" + ("*" * 6) if len(s) > keep else "…"


async def ws_smoke_test(ws_url: str) -> dict:
    """Liga ao WS demo: confirma saldo + receção de ticks."""
    out: dict = {}
    client = DerivClient(ws_url=ws_url)
    await client.connect()
    try:
        # --- saldo + verificação de segurança do loginid ---
        try:
            resp = await client.send({"balance": 1})
            bal = resp.get("balance", resp.get("data", {}))
            loginid = str(bal.get("loginid", ""))
            out["balance"] = {
                "balance": bal.get("balance"),
                "currency": bal.get("currency", ""),
                "loginid": loginid,
            }
            # Defesa em profundidade: prefixos de conta real (ex.: CR...) são proibidos
            if loginid and loginid.upper().startswith("CR"):
                raise RealAccountError(
                    f"loginid {loginid} parece ser de CONTA REAL no canal demo — "
                    "OPERAÇÃO BLOQUEADA."
                )
        except RealAccountError:
            raise
        except Exception as e:
            out["balance_error"] = str(e)

        # --- ticks rápidos no canal demo ---
        first, queue = await client.ticks("R_100")
        stream_id = first.get("subscription", {}).get("id")
        ticks = []
        t0 = datetime.now(timezone.utc)
        while (datetime.now(timezone.utc) - t0).total_seconds() < 6 and len(ticks) < 3:
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=6)
                tick = msg.get("tick", {})
                if tick:
                    ticks.append(tick.get("quote"))
            except asyncio.TimeoutError:
                break
        if stream_id:
            await client.forget(stream_id)
        out["ticks_received"] = len(ticks)
        out["last_quotes"] = ticks
    finally:
        await client.close()
    return out


def main() -> int:
    print("  ETAPA 3 — Configuração da conta DEMO")
    print(f"  Ficheiro de config: {ENV_PATH}")

    # ---------------------------------------------------------- 1) config
    sep("1) CREDENCIAIS (config/.env)")
    if not os.path.exists(ENV_PATH):
        print("  ❌ config/.env não existe.")
        print("     Copie config/.env.example para config/.env e preencha:")
        print("       DERIV_APP_ID=...   (App ID da app tipo PAT)")
        print("       DERIV_TOKEN=...    (Personal Access Token, escopos read+trade)")
        return 1
    load_dotenv(ENV_PATH)
    app_id = os.environ.get("DERIV_APP_ID", "").strip()
    token = os.environ.get("DERIV_TOKEN", "").strip()
    if not app_id or not token or token.startswith("COLE_AQUI"):
        print("  ❌ DERIV_APP_ID / DERIV_TOKEN não preenchidos em config/.env")
        return 1
    print(f"  ✅ App ID : {app_id}")
    print(f"  ✅ Token  : {mask(token)} (oculto)")

    rest = DerivREST(app_id=app_id, token=token)

    # ---------------------------------------------------------- 2) contas
    sep("2) CONTAS DISPONÍVEIS (GET /trading/v1/options/accounts)")
    try:
        accounts = rest.get_accounts()
    except DerivRESTError as e:
        print(f"  ❌ {e}")
        return 1

    print(f"  {'Account ID':<16}{'Tipo':<8}{'Moeda':<8}{'Saldo':<14}{'Estado':<10}")
    print(f"  {'-'*15} {'-'*7} {'-'*7} {'-'*13} {'-'*9}")
    for a in accounts:
        print(f"  {str(a.get('account_id','')):<16}"
              f"{str(a.get('account_type','')):<8}"
              f"{str(a.get('currency','')):<8}"
              f"{str(a.get('balance','')):<14}"
              f"{str(a.get('status','')):<10}")

    # ---------------------------------------------------------- 3) demo ONLY
    sep("3) SELEÇÃO SEGURA DA CONTA DEMO")
    try:
        demo = rest.get_demo_account()
    except RealAccountError as e:
        print(f"  🛑 {e}")
        return 2
    except DerivRESTError as e:
        print(f"  ❌ {e}")
        return 1

    print(f"  ✅ Conta DEMO selecionada: {demo['account_id']} "
          f"({demo['currency']}, saldo {demo['balance']})")
    n_real = sum(1 for a in accounts if a.get("account_type") == "real")
    if n_real:
        print(f"  🛡️  {n_real} conta(s) real(is) detetada(s) — IGNORADAS por completo "
              f"(operação em conta real é proibida)")

    # ---------------------------------------------------------- 4) OTP + WS
    sep("4) OTP + LIGAÇÃO WEBSOCKET DEMO (/ws/demo)")
    try:
        ws_url = rest.get_demo_ws_url(demo["account_id"])
    except RealAccountError as e:
        print(f"  🛑 {e}")
        return 2
    except DerivRESTError as e:
        print(f"  ❌ {e}")
        return 1
    print(f"  ✅ OTP emitido (uso único, validade 120 s)")
    print(f"  ✅ URL validada: .../ws/demo?otp=*** (OTP oculto)")

    # ---------------------------------------------------------- 5) smoke test
    sep("5) SMOKE TEST NO CANAL DEMO")
    try:
        result = asyncio.run(ws_smoke_test(ws_url))
    except Exception as e:
        print(f"  ❌ Falha na ligação WS demo: {e}")
        return 1

    bal = result.get("balance")
    if bal:
        print(f"  ✅ SALDO CONFIRMADO: {bal.get('balance')} {bal.get('currency', '')} "
              f"(loginid: {bal.get('loginid', '?')})")
    else:
        print(f"  ⚠️  Saldo não obtido via WS: {result.get('balance_error')}")
        print(f"     (saldo REST confirmado: {demo['balance']} {demo['currency']})")
    print(f"  ✅ Ticks recebidos no canal demo: {result.get('ticks_received', 0)} "
          f"(últimos: {result.get('last_quotes', [])})")

    # ---------------------------------------------------------- sessão
    session = {
        "account_id": demo["account_id"],
        "account_type": "demo",
        "currency": demo["currency"],
        "balance": demo["balance"],
        "app_id": app_id,
        "connected_at": datetime.now(timezone.utc).isoformat(),
        "ws_channel": "demo",
    }
    os.makedirs(os.path.dirname(SESSION_PATH), exist_ok=True)
    with open(SESSION_PATH, "w") as f:
        json.dump(session, f, indent=2)
    print(f"\n  💾 Sessão guardada em data/session.json (sem token/OTP)")

    sep("ETAPA 3 CONCLUÍDA")
    print("  🎉 Conta DEMO configurada e validada!")
    print("     Próximo: ETAPA 4 — estudo do mercado de Dígitos e desenvolvimento")
    print("     de estratégias com gestão de risco rigorosa.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except RealAccountError as e:
        print(f"\n  🛑 CONTA REAL DETETADA — TUDO PARADO:\n  {e}")
        sys.exit(2)
