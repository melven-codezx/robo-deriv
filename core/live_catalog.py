"""
core/live_catalog.py — CATÁLOGO EM TEMPO REAL (60 segundos) para o robô.

Opção 3 do menu: subscreve ticks AO VIVO de todos os pares (R_*/1HZ*) durante
60 segundos, mede a distribuição REAL dos dígitos nessa janela e junta os
payouts reais (motor DIGITOVER 1 · escudo DIGITUNDER 6) para calcular o mesmo
SCORE do scanner — mas com dados de TEMPO REAL em vez de histórico.

NOTA HONESTA: todos os contratos de dígitos têm EV negativo por design;
o catálogo escolhe o MENOS NEGATIVO. Scores de janelas curtas são ruidosos.
"""
from __future__ import annotations

import asyncio

from core.scanner import ESCUDO, MOTOR, last_digit, probe_contract


async def _consume(queue: asyncio.Queue, acc: list) -> None:
    """Acumula o último dígito de cada tick recebido."""
    while True:
        msg = await queue.get()
        tick = msg.get("tick", msg) if isinstance(msg, dict) else {}
        d = last_digit(tick.get("quote"))
        if d is not None:
            acc.append(d)


async def live_catalog(client, seconds: int = 60,
                       symbols: list[str] | None = None,
                       motor_gate: float = 1.15,
                       escudo_gate: float = 1.55,
                       progress: bool = True) -> list[dict]:
    """Corre `seconds` segundos de catálogo ao vivo. Devolve linhas ordenadas
    por score (mesma fórmula do scanner) com métricas da janela em tempo real.
    """
    # 1) símbolos candidatos (abertos)
    if symbols is None:
        resp = await client.send({"active_symbols": "brief"})
        symbols = []
        for r in resp.get("active_symbols", []):
            s = str(r.get("underlying_symbol") or r.get("symbol") or "")
            if s and r.get("exchange_is_open") and s.startswith(("R_", "1HZ")):
                symbols.append(s)

    # 2) payouts reais (sondagem escalonada — evita RateLimit)
    rows: dict[str, dict] = {}
    for sym in symbols:
        row: dict = {"symbol": sym}
        try:
            r_m = await probe_contract(client, sym, MOTOR[0], MOTOR[1])
            await asyncio.sleep(0.05)
            r_e = await probe_contract(client, sym, ESCUDO[0], ESCUDO[1])
            row.update(motor_ratio=r_m, escudo_ratio=r_e)
        except Exception as e:  # noqa: BLE001
            row["error"] = str(e)[:48]
        rows[sym] = row
        await asyncio.sleep(0.05)

    # 3) subscrições de ticks AO VIVO (escalonadas)
    counters: dict[str, list] = {}
    consumers: list[asyncio.Task] = []
    for sym in symbols:
        if "error" in rows[sym]:
            continue
        try:
            _init, queue = await client.ticks(sym)
            counters[sym] = []
            consumers.append(asyncio.create_task(_consume(queue, counters[sym])))
        except Exception as e:  # noqa: BLE001
            rows[sym]["error"] = f"ticks: {str(e)[:32]}"
        await asyncio.sleep(0.3)

    # 4) recolha em tempo real
    step = 10
    for done in range(step, seconds + 1, step):
        await asyncio.sleep(step)
        if progress:
            total = sum(len(v) for v in counters.values())
            print(f"  ⏱  {done:>3}/{seconds}s · {total} ticks ao vivo recebidos "
                  f"({len(counters)} pares)...", flush=True)
    resto = seconds % step
    if resto:
        await asyncio.sleep(resto)

    # 5) parar streams (best effort)
    for t in consumers:
        t.cancel()
    for t in consumers:
        try:
            await t
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    try:
        await client.forget_all("ticks")
    except Exception:  # noqa: BLE001
        pass

    # 6) estatísticas da janela + score (fórmula idêntica ao scanner)
    out: list[dict] = []
    for sym in symbols:
        row = rows[sym]
        if "error" in row:
            out.append(row)
            continue
        digits = counters.get(sym, [])
        n = len(digits) or 1
        p_over1 = sum(1 for d in digits if d > 1) / n
        p_under6 = sum(1 for d in digits if d < 6) / n
        from collections import Counter
        cnt = Counter(digits)
        best_digit, best_n = (cnt.most_common(1)[0] if cnt else (None, 0))
        ev_m_t = MOTOR[2] * row["motor_ratio"] - 1
        ev_e_t = ESCUDO[2] * row["escudo_ratio"] - 1
        ev_m_e = p_over1 * row["motor_ratio"] - 1
        ev_e_e = p_under6 * row["escudo_ratio"] - 1
        row.update({
            "n_ticks": len(digits),
            "p_over1": p_over1,
            "p_under6": p_under6,
            "best_digit": best_digit,
            "best_digit_pct": (best_n / n) if digits else 0.0,
            "ev_motor": 0.5 * (ev_m_t + ev_m_e),
            "ev_escudo": 0.5 * (ev_e_t + ev_e_e),
            "score": 0.6 * ((ev_m_t + ev_m_e) / 2) + 0.4 * ((ev_e_t + ev_e_e) / 2),
            "ok": row["motor_ratio"] >= motor_gate and row["escudo_ratio"] >= escudo_gate,
        })
        out.append(row)

    out.sort(key=lambda r: r.get("score", -9.0), reverse=True)
    return out


def format_live_table(rows: list[dict], top: int = 10, seconds: int = 60) -> str:
    lines = [
        f"  ⚡ CATÁLOGO {seconds}s EM TEMPO REAL",
        f"  {'#':<3}{'PAR':<12}{'PAYOUT M':>9}{'PAYOUT E':>9}{'TICKS':>7}"
        f"{'%OVER1':>8}{'%UNDER6':>9}{'DÍG.QUENTE':>12}{'SCORE':>9}  {'ESTADO':<8}",
        f"  {'-'*2} {'-'*11} {'-'*8} {'-'*8} {'-'*6} {'-'*7} {'-'*8} {'-'*11} {'-'*8}  {'-'*7}",
    ]
    for i, r in enumerate(rows[:top], 1):
        if "error" in r:
            lines.append(f"  {i:<3}{r['symbol']:<12}{'—':>9}{'—':>9}{'—':>7}"
                         f"{'—':>8}{'—':>9}{'—':>12}{'—':>9}  erro")
            continue
        estado = "✅ ok" if r.get("ok") else "⚠️ gate"
        d = r.get("best_digit")
        d_txt = f"{d} ({r['best_digit_pct']:.0%})" if d is not None else "—"
        lines.append(
            f"  {i:<3}{r['symbol']:<12}{r['motor_ratio']:>9.3f}{r['escudo_ratio']:>9.3f}"
            f"{r['n_ticks']:>7}{r['p_over1']:>8.1%}{r['p_under6']:>9.1%}"
            f"{d_txt:>12}{r['score']:>+9.4f}  {estado:<8}")
    return "\n".join(lines)
