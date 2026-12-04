"""
ETAPA 2 — Validação da API da Deriv SEM CONTA (App ID público de testes).

O que este script valida:
  1. Conexão WebSocket ao servidor da API (wss://api.derivws.com/trading/v1/options/ws/public)
  2. Round-trip de pedidos (ping -> pong) e latência
  3. Contratos de Dígitos disponíveis para o símbolo (contracts_for)
  4. Histórico de ticks + distribuição do último dígito (ticks_history)
  5. Ticks AO VIVO em tempo real + distribuição do último dígito (stream)

NÃO utiliza token nem conta. Seguro e sem qualquer operação financeira.

Uso:  .venv/bin/python scripts/test_api_connection.py [SIMBOLO]
Ex.:  .venv/bin/python scripts/test_api_connection.py R_100
"""
from __future__ import annotations

import asyncio
import os
import sys
import time
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core.deriv_client import DerivClient, DEFAULT_APP_ID, last_digit_from_quote  # noqa: E402

SYMBOL = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DERIV_SYMBOL", "R_100")
HIST_COUNT = 200
LIVE_SECONDS = 20
EXPECTED_DIGIT_CONTRACTS = {
    "DIGITMATCH", "DIGITDIFF", "DIGITEVEN", "DIGITODD", "DIGITOVER", "DIGITUNDER",
}

results: dict[str, bool] = {}


def sep(title: str) -> None:
    print(f"\n{'=' * 62}\n  {title}\n{'=' * 62}")


def digit_distribution(digits: list[int]) -> None:
    total = len(digits)
    counter = Counter(digits)
    print(f"  {'Dígito':<8}{'Ocorrências':<14}{'Frequência':<12}")
    print(f"  {'-'*8} {'-'*13} {'-'*11}")
    for d in range(10):
        n = counter.get(d, 0)
        bar = "█" * round(30 * n / max(total, 1))
        pct = 100 * n / total if total else 0
        print(f"  {d:<8}{n:<14}{pct:>5.1f}%  {bar}")
    evens = sum(counter.get(d, 0) for d in (0, 2, 4, 6, 8))
    odds = total - evens
    print(f"\n  Par (Even): {evens} ({100*evens/max(total,1):.1f}%)  |  "
          f"Ímpar (Odd): {odds} ({100*odds/max(total,1):.1f}%)")
    over4 = sum(counter.get(d, 0) for d in (5, 6, 7, 8, 9))
    print(f"  Over 4 (>4): {over4} ({100*over4/max(total,1):.1f}%)  |  "
          f"Under 4 (<4): {total-over4-counter.get(4,0)} "
          f"({100*(total-over4-counter.get(4,0))/max(total,1):.1f}%)  |  "
          f"Exato 4: {counter.get(4,0)}")


async def main() -> None:
    app_id = os.environ.get("DERIV_APP_ID", DEFAULT_APP_ID)
    print(f"  App ID de testes : {app_id}  (público, sem token)")
    print(f"  Símbolo          : {SYMBOL}")
    print(f"  Modo             : SEM CONTA — apenas leitura de mercado")

    client = DerivClient(app_id=app_id)

    try:
        # ---------------------------------------------------- 1) Conexão
        sep("1) CONEXÃO WEBSOCKET")
        t0 = time.time()
        await client.connect()
        print(f"  ✅ Ligado a {client.url}")
        print(f"     Tempo de ligação: {(time.time()-t0)*1000:.0f} ms")
        results["Conexão WebSocket"] = True

        # ---------------------------------------------------- 2) Ping
        sep("2) ROUND-TRIP DE PEDIDOS (ping)")
        t0 = time.time()
        pong = await client.ping()
        latency = (time.time() - t0) * 1000
        print(f"  ✅ Resposta: {pong.get('msg_type')} (echo_req.ping={pong.get('echo_req', {}).get('ping')})")
        print(f"     Latência round-trip: {latency:.0f} ms")
        results["Pedidos (ping/pong)"] = True

        # ---------------------------------------------------- 3) Contratos
        sep("3) CONTRATOS DE DÍGITOS DISPONÍVEIS (contracts_for)")
        resp = await client.contracts_for(SYMBOL)
        available = resp.get("contracts_for", {}).get("available", [])
        digit_contracts = [
            c for c in available if str(c.get("contract_type", "")).startswith("DIGIT")
        ]
        found_types = {c.get("contract_type") for c in digit_contracts}
        print(f"  {'Tipo':<14}{'Nome':<24}{'Barrier':<12}")
        print(f"  {'-'*13} {'-'*23} {'-'*11}")
        for c in digit_contracts:
            barrier = c.get("barrier", "")
            print(f"  {c.get('contract_type',''):<14}"
                  f"{str(c.get('display_name',''))[:23]:<24}{str(barrier)[:11]:<12}")
        missing = EXPECTED_DIGIT_CONTRACTS - found_types
        if not missing:
            print(f"\n  ✅ Os 6 tipos de contratos de Dígitos estão disponíveis!")
            results["Contratos de Dígitos"] = True
        else:
            print(f"\n  ⚠️  Tipos em falta: {missing}")
            results["Contratos de Dígitos"] = len(found_types) > 0

        # ---------------------------------------------------- 4) Histórico
        sep(f"4) HISTÓRICO DE TICKS + LAST DIGIT ({HIST_COUNT} ticks)")
        hist = await client.ticks_history(SYMBOL, count=HIST_COUNT)
        history = hist.get("history", {})
        prices = history.get("prices", [])
        times = history.get("times", [])
        digits = [last_digit_from_quote(p) for p in prices]
        print(f"  ✅ Recebidos {len(prices)} ticks "
              f"(epoch {times[0]} .. {times[-1]})" if prices else "  ❌ Sem dados")
        if prices:
            print(f"  Últimas 20 cotações (com dígito):")
            last20 = list(zip(prices[-20:], digits[-20:]))
            line = "   "
            for p, d in last20:
                line += f"{p}→{d}  "
            print(line)
            print(f"\n  Distribuição do último dígito (histórico):")
            digit_distribution(digits)
            results["Histórico de ticks"] = True
        else:
            results["Histórico de ticks"] = False

        # ---------------------------------------------------- 5) Ao vivo
        sep(f"5) TICKS AO VIVO EM TEMPO REAL ({LIVE_SECONDS}s de stream)")
        first, queue = await client.ticks(SYMBOL)
        stream_id = first.get("subscription", {}).get("id")
        tick0 = first.get("tick", {})
        print(f"  ✅ Stream ativo (subscription id: {stream_id})")
        print(f"     Primeiro tick: quote={tick0.get('quote')} "
              f"last_digit={tick0.get('last_digit')} epoch={tick0.get('epoch')}")

        live_digits: list[int] = []
        live_quotes: list[str] = []
        t_start = time.time()
        while True:
            remaining = LIVE_SECONDS - (time.time() - t_start)
            if remaining <= 0:
                break
            try:
                msg = await asyncio.wait_for(queue.get(), timeout=remaining)
            except asyncio.TimeoutError:
                break
            tick = msg.get("tick", {})
            if not tick:
                continue
            quote = tick.get("quote", "")
            d = tick.get("last_digit")
            if d is None:
                d = last_digit_from_quote(quote)
            live_digits.append(int(d))
            live_quotes.append(str(quote))

        elapsed = time.time() - t_start
        if stream_id:
            await client.forget(stream_id)

        if live_digits:
            rate = len(live_digits) / elapsed
            print(f"  ✅ {len(live_digits)} ticks recebidos em {elapsed:.1f}s "
                  f"({rate:.2f} ticks/segundo)")
            print(f"  Últimas 20 cotações ao vivo (com dígito):")
            line = "   "
            for q, d in list(zip(live_quotes, live_digits))[-20:]:
                line += f"{q}→{d}  "
            print(line)
            print(f"\n  Distribuição do último dígito (ao vivo):")
            digit_distribution(live_digits)
            results["Ticks ao vivo (tempo real)"] = True
        else:
            print("  ❌ Nenhum tick ao vivo recebido")
            results["Ticks ao vivo (tempo real)"] = False

    finally:
        await client.close()

    # ---------------------------------------------------- Relatório final
    sep("RELATÓRIO FINAL DE VALIDAÇÃO DA API")
    all_ok = True
    for name, ok in results.items():
        print(f"  {'✅' if ok else '❌'}  {name}")
        all_ok = all_ok and ok
    print()
    if all_ok:
        print("  🎉 VALIDAÇÃO CONCLUÍDA COM SUCESSO!")
        print("     A API está operacional. Próximo passo: configurar conta DEMO")
        print("     (App ID + Token) — Etapa 3.")
    else:
        print("  ⚠️  Validação incompleta — ver pontos ❌ acima.")
    return all_ok


if __name__ == "__main__":
    ok = asyncio.run(main())
    sys.exit(0 if ok else 1)
