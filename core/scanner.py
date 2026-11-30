"""
core/scanner.py — CATÁLOGO INTELIGENTE de pares/índices para o robô.

Analisa cada símbolo disponível medindo:
  - payout REAL do motor (DIGITOVER 1) e do escudo (DIGITUNDER 6), 1 tick
  - distribuição REAL dos últimos N dígitos (win rates empíricos)
  - EV teórico + EV empírico -> SCORE (0.6 motor + 0.4 escudo)

Apenas símbolos que passem os gates do Payout Sniper são elegíveis ("ok").
NOTA HONESTA: todos os contratos de dígitos têm EV negativo por design;
o catálogo escolhe o MENOS NEGATIVO (maior payout).
"""
from __future__ import annotations

import asyncio

MOTOR = ("DIGITOVER", "1", 0.80)     # contract, barrier, win_prob teórica
ESCUDO = ("DIGITUNDER", "6", 0.60)


def last_digit(price) -> int | None:
    s = str(price).strip()
    for ch in reversed(s):
        if ch.isdigit():
            return int(ch)
        if ch != ".":
            break
    return None


async def probe_contract(client, symbol: str, contract: str, barrier: str) -> float:
    """Devolve o rácio payout/ask (stake 1, 1 tick). Lança erro se indisponível."""
    resp = await client.proposal(contract, 1.0, symbol, barrier=barrier,
                                 duration=1, duration_unit="t")
    prop = resp.get("proposal", {})
    ask = float(prop.get("ask_price", 0))
    payout = float(prop.get("payout", 0))
    if not ask:
        raise ValueError("sem ask_price")
    return payout / ask


async def digit_stats(client, symbol: str, count: int = 200) -> dict:
    h = await client.ticks_history(symbol, count=count)
    prices = h.get("history", {}).get("prices", [])
    digits = [d for d in (last_digit(p) for p in prices) if d is not None]
    n = len(digits) or 1
    return {
        "n": len(digits),
        "p_over1": sum(1 for d in digits if d > 1) / n,
        "p_under6": sum(1 for d in digits if d < 6) / n,
    }


async def scan_symbols(client, symbols: list[str] | None = None,
                       motor_gate: float = 1.15, escudo_gate: float = 1.55,
                       ticks: int = 200) -> list[dict]:
    if symbols is None:
        resp = await client.send({"active_symbols": "brief"})
        rows = resp.get("active_symbols", [])
        symbols = []
        for r in rows:
            s = str(r.get("underlying_symbol") or r.get("symbol") or "")
            if s and r.get("exchange_is_open") and s.startswith(("R_", "1HZ", "frx")):
                symbols.append(s)

    out: list[dict] = []
    for sym in symbols:
        row: dict = {"symbol": sym}
        try:
            r_m = await probe_contract(client, sym, MOTOR[0], MOTOR[1])
            await asyncio.sleep(0.05)
            r_e = await probe_contract(client, sym, ESCUDO[0], ESCUDO[1])
            await asyncio.sleep(0.05)
            stats = await digit_stats(client, sym, ticks)
        except Exception as e:                      # símbolo sem dígitos/etc
            row["error"] = str(e)[:48]
            out.append(row)
            continue

        ev_m_t = MOTOR[2] * r_m - 1                 # EV teórico motor
        ev_e_t = ESCUDO[2] * r_e - 1                # EV teórico escudo
        ev_m_e = stats["p_over1"] * r_m - 1         # EV empírico motor
        ev_e_e = stats["p_under6"] * r_e - 1        # EV empírico escudo
        row.update({
            "motor_ratio": r_m, "escudo_ratio": r_e,
            "p_over1": stats["p_over1"], "p_under6": stats["p_under6"],
            "n_ticks": stats["n"],
            "ev_motor": 0.5 * (ev_m_t + ev_m_e),
            "ev_escudo": 0.5 * (ev_e_t + ev_e_e),
            "score": 0.6 * ((ev_m_t + ev_m_e) / 2) + 0.4 * ((ev_e_t + ev_e_e) / 2),
            "ok": r_m >= motor_gate and r_e >= escudo_gate,
        })
        out.append(row)

    out.sort(key=lambda r: r.get("score", -9.0), reverse=True)
    return out


def format_table(rows: list[dict], top: int = 10) -> str:
    lines = [f"  {'#':<3}{'PAR':<12}{'PAYOUT M':>9}{'PAYOUT E':>9}"
             f"{'%OVER1':>8}{'%UNDER6':>9}{'SCORE':>9}  {'ESTADO':<8}",
             f"  {'-'*2} {'-'*11} {'-'*8} {'-'*8} {'-'*7} {'-'*8} {'-'*8}  {'-'*7}"]
    for i, r in enumerate(rows[:top], 1):
        if "error" in r:
            lines.append(f"  {i:<3}{r['symbol']:<12}{'—':>9}{'—':>9}{'—':>8}{'—':>9}{'—':>9}  erro")
            continue
        estado = "✅ ok" if r["ok"] else "⚠️ gate"
        lines.append(f"  {i:<3}{r['symbol']:<12}{r['motor_ratio']:>9.3f}{r['escudo_ratio']:>9.3f}"
                     f"{r['p_over1']:>8.1%}{r['p_under6']:>9.1%}{r['score']:>+9.4f}  {estado:<8}")
    return "\n".join(lines)
