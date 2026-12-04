#!/usr/bin/env python3
"""
scripts/robo.py — ROBO DERIV · MARTI-ESCUDO v5 — interface interativa para TERMUX.

FLUXO (exigido pelo Supervisor):
  1) Pergunta o TOKEN (nunca ecoado) — pode guardar em config/.env
  2) Modo: 1 - Demo (Virtual) | 2 - Real (BLOQUEADO) | 3 - ⚡ Catálogo 60s em tempo real
  3) Acede à conta (mostra conta + saldo)
  4) Pergunta: Stake, TP, SL, Nº de GALES (máx. 4), Duração do TICKET (ticks)
  5) Inicia o robô (protocolo híbrido: motor OverOne + MARTI-ESCUDO nas perdas)

SEGURANÇA: apenas conta DEMO. Se o token for de conta real, o robô recusa e termina.
"""
from __future__ import annotations

import asyncio
import os
import sys

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE_DIR)
sys.path.insert(0, os.path.join(BASE_DIR, "scripts"))

from dotenv import load_dotenv  # noqa: E402

from core.deriv_client import DerivClient  # noqa: E402
from core.marti import MartiEscudo  # noqa: E402
from core.rest_api import DerivREST, DerivRESTError, RealAccountError  # noqa: E402
from execute_hybrid import (  # noqa: E402
    MOTOR, ESCUDO_MIN_RATIO, SafeClient, SessionGuard, enter, escudo_cfg,
    load_day, save_day,
)

ENV_PATH = os.path.join(BASE_DIR, "config", ".env")
GALES_MAX = 4          # máximo permitido (validado por simulação: expo. máx. controlada)
TICKS_MIN, TICKS_MAX = 1, 10

# ---------------- Cores (fallback limpo sem TTY) ----------------
USE_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


class C:
    def __getattr__(self, name):
        codes = {"bold": "1", "cyan": "96", "green": "92", "red": "91",
                 "yellow": "93", "pink": "95", "dim": "2", "white": "97",
                 "bg": "104"}
        if USE_COLOR:
            return f"\033[{codes[name]}m"
        return ""


c = C()
RESET = "\033[0m" if USE_COLOR else ""


def banner() -> None:
    print(f"""{c.bold}{c.cyan}
   ╔══════════════════════════════════════════════════╗
   ║      🤖  ROBO DERIV · MARTI-ESCUDO  v5  🤖       ║
   ║      Motor OverOne + Martingale de Recuperação    ║
   ║      ⚡  TERMINAL TERMUX  ·  GROK-STYLE  ⚡       ║
   ╚══════════════════════════════════════════════════╝{RESET}
{c.dim}   Conta DEMO apenas · Payout Sniper · SL rígido{RESET}""")


def ask_float(label: str, default: float, lo: float | None = None,
              hi: float | None = None) -> float:
    while True:
        raw = input(f"  {c.cyan}{label} [{default}]:{RESET} ").strip().replace(",", ".")
        if raw == "":
            val = default
        else:
            try:
                val = float(raw)
            except ValueError:
                print(f"  {c.red}Valor inválido.{RESET}")
                continue
        if (lo is not None and val < lo) or (hi is not None and val > hi):
            lim = []
            if lo is not None:
                lim.append(f"mínimo {lo}")
            if hi is not None:
                lim.append(f"máximo {hi}")
            print(f"  {c.red}Fora do permitido ({' e '.join(lim)}).{RESET}")
            continue
        return round(val, 2)


def ask_int(label: str, default: int, lo: int, hi: int, nota: str = "") -> int:
    while True:
        raw = input(f"  {c.cyan}{label} [{default}]:{RESET} ").strip()
        if raw == "":
            val = default
        else:
            try:
                val = int(raw)
            except ValueError:
                print(f"  {c.red}Valor inválido.{RESET}")
                continue
        if val < lo or val > hi:
            print(f"  {c.red}{nota or f'Permitido: {lo} a {hi}'}{RESET}")
            continue
        return val


def ask_secret(label: str) -> str:
    """Pede segredo SEM ecoar (mostra ***). Funciona no Termux (termios raw)."""
    if not sys.stdin.isatty():
        return input(f"  {c.cyan}{label}:{RESET} ").strip()
    import termios
    import tty
    fd = sys.stdin.fileno()
    old = termios.tcgetattr(fd)
    try:
        print(f"  {c.cyan}{label} (oculto):{RESET} ", end="", flush=True)
        tty.setraw(fd)
        buf = ""
        while True:
            ch = sys.stdin.read(1)
            if ch in ("\r", "\n"):
                break
            if ch in ("\x7f", "\x08"):          # backspace
                if buf:
                    buf = buf[:-1]
                    print("\b \b", end="", flush=True)
                continue
            if ch == "\x03":                     # Ctrl+C
                raise KeyboardInterrupt
            if ch == "\x04":                     # Ctrl+D
                break
            buf += ch
            print("*", end="", flush=True)
        print()
        return buf.strip()
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old)


def save_env(app_id: str, token: str) -> None:
    os.makedirs(os.path.dirname(ENV_PATH), exist_ok=True)
    with open(ENV_PATH, "w") as f:
        f.write(f"DERIV_APP_ID={app_id}\nDERIV_TOKEN={token}\n"
                f"DERIV_SYMBOL=R_100\n")
    try:
        os.chmod(ENV_PATH, 0o600)
    except OSError:
        pass
    print(f"  {c.green}✅ Credenciais guardadas em config/.env (permissões 600){RESET}")


def step_credentials() -> tuple[str, str]:
    load_dotenv(ENV_PATH)
    saved_app = os.environ.get("DERIV_APP_ID", "")
    saved_tok = os.environ.get("DERIV_TOKEN", "")

    print(f"\n{c.bold}── PASSO 1 · CREDENCIAIS DA CONTA DERIV ──{RESET}")
    if saved_tok:
        raw = ask_secret("Token Deriv [Enter = usar o guardado]")
        token = raw if raw else saved_tok
    else:
        print(f"  {c.dim}(crie um token em app.deriv.com → Configurações → API){RESET}")
        token = ask_secret("Token Deriv (não será visível)")
    if not token:
        print(f"{c.red}Token vazio — impossível continuar.{RESET}")
        sys.exit(2)

    app_id = saved_app or "1089"
    raw = input(f"  {c.cyan}App ID [{app_id}]:{RESET} ").strip()
    app_id = raw or app_id

    if token != saved_tok:
        raw = input(f"  {c.cyan}Guardar token em config/.env? (s/N):{RESET} ").strip().lower()
        if raw == "s":
            save_env(app_id, token)
    return app_id, token


def step_account_type() -> str:
    print(f"\n{c.bold}── PASSO 2 · MODO DE OPERAÇÃO ──{RESET}")
    print(f"  1 - Demo (Virtual)")
    print(f"  2 - Real")
    print(f"  3 - ⚡ Catálogo 60s (tempo real — encontra o melhor par)")
    op = input(f"  {c.cyan}Opção [1]:{RESET} ").strip() or "1"
    if op == "2":
        print(f"""
  {c.red}{c.bold}🚫 OPERAÇÕES EM CONTA REAL — BLOQUEADAS POR POLÍTICA DE SEGURANÇA.{RESET}
  {c.red}   Este agente opera EXCLUSIVAMENTE em conta DEMO (virtual).{RESET}
  {c.red}   A terminar por segurança. Reinicie e escolha a opção 1.{RESET}""")
        sys.exit(2)
    if op not in ("1", "3"):
        print(f"  {c.red}Opção inválida.{RESET}")
        sys.exit(2)
    return op


async def step_connect(app_id: str, token: str):
    print(f"\n{c.bold}── PASSO 3 · LIGAR À CONTA ──{RESET}")
    rest = DerivREST(app_id, token)
    try:
        demo = rest.get_demo_account()
    except RealAccountError as e:
        print(f"\n  {c.red}{c.bold}🛑 CONTA REAL DETETADA — PARADO IMEDIATAMENTE:{RESET}\n  {e}")
        sys.exit(2)
    except DerivRESTError as e:
        print(f"  {c.red}❌ Token/App ID inválidos ou sem acesso: {e}{RESET}")
        sys.exit(2)

    ws_url = rest.get_demo_ws_url(demo["account_id"])
    client = SafeClient(rest, demo["account_id"])   # reconexão automática (4G)
    bal = await client.send({"balance": 1})
    b = bal.get("balance", {})
    loginid = str(b.get("loginid", ""))
    if loginid.upper().startswith("CR"):
        print(f"\n  {c.red}{c.bold}🛑 loginid {loginid} é de CONTA REAL — BLOQUEADO.{RESET}")
        await client.close()
        sys.exit(2)
    print(f"  {c.green}✅ Conta DEMO ligada: {loginid} · "
          f"Saldo: {b.get('balance')} {b.get('currency')}{RESET}")
    return client, demo


async def step_catalog(client: DerivClient) -> tuple[str, list]:
    print(f"\n{c.bold}── PASSO 3.5 · CATÁLOGO INTELIGENTE DE PARES ──{RESET}")
    raw = input(f"  {c.cyan}Analisar todos os pares e escolher o melhor? (s/N):"
                f"{RESET} ").strip().lower()
    if raw != "s":
        return os.environ.get("DERIV_SYMBOL", "R_100"), []
    print(f"  {c.yellow}ℹ️  Amostra de dígitos para análise:{RESET}")
    print(f"  {c.green}1{RESET} - 200 dígitos (recomendado — estável)")
    print(f"  {c.green}2{RESET} - 25 dígitos (reage mais depressa, mas ruidoso)")
    op = (input(f"  {c.cyan}Opção [1]:{RESET} ").strip() or "1")
    ticks = 25 if op == "2" else 200
    from core.scanner import format_table, scan_symbols
    print(f"  {c.dim}a medir payouts reais + últimos {ticks} dígitos de cada par...{RESET}")
    rows = await scan_symbols(client, ticks=ticks)
    print(format_table(rows, top=10))
    eligible = [r for r in rows if r.get("ok")]
    if eligible:
        b = eligible[0]
        print(f"\n  🏆 MELHOR PAR: {c.bold}{b['symbol']}{RESET} "
              f"(score {b['score']:+.4f} · payouts {b['motor_ratio']:.3f}/"
              f"{b['escudo_ratio']:.3f})")
        return b["symbol"], rows
    print(f"\n  {c.yellow}⚠️ Nenhum par passa os gates do Payout Sniper — a usar R_100.{RESET}")
    return os.environ.get("DERIV_SYMBOL", "R_100"), rows


def ask_pair(default_symbol: str, rows: list) -> str:
    """Menu NUMERADO de pares: digitar só o número (ex.: 1)."""
    opts = [r["symbol"] for r in rows if r.get("symbol") and "error" not in r][:8]
    if not opts:
        opts = ["R_100", "R_75", "R_50", "R_25", "R_10", "1HZ100V", "1HZ50V", "1HZ30V"]
    if default_symbol and default_symbol not in opts:
        opts.insert(0, default_symbol)
    print(f"  {c.yellow}ℹ️  Digite apenas o NÚMERO do par (ou escreva o nome){RESET}")
    for i, s in enumerate(opts, 1):
        score = ""
        for r in rows:
            if r.get("symbol") == s and "score" in r:
                score = f"  (score {r['score']:+.4f})"
                break
        tag = "  ⭐ recomendado" if s == default_symbol else ""
        print(f"  {c.green}{i}{RESET} - {s}{score}{tag}")
    while True:
        raw = input(f"  {c.cyan}Escolha o par [{default_symbol}]:{RESET} ").strip()
        if raw == "":
            return default_symbol
        if raw.isdigit():
            n = int(raw)
            if 1 <= n <= len(opts):
                return opts[n - 1]
            print(f"  {c.red}Número fora do menu (1-{len(opts)}).{RESET}")
            continue
        return raw.upper()


def step_params(default_symbol: str, rows: list | None = None) -> dict:
    print(f"\n{c.bold}── PASSO 4 · PARÂMETROS DA SESSÃO ──{RESET}")
    default_sym = default_symbol or os.environ.get("DERIV_SYMBOL", "R_100")
    symbol = ask_pair(default_sym, rows or [])
    stake = ask_float("Stake (USD)", 1.00, lo=0.35, hi=10000)
    tp = ask_float("TP da sessão (lucro alvo, USD)", 1.50, lo=0.10)
    sl_mag = ask_float("SL da sessão (perda máxima, USD) — ex.: 10", 10.00, lo=0.35)
    print(f"  {c.yellow}ℹ️  Máximo de gales permitido: {GALES_MAX} "
          f"(teto de segurança do MARTI-ESCUDO){RESET}")
    gales = ask_int("Nº de gales", GALES_MAX, 1, GALES_MAX,
                    nota=f"Máximo permitido: {GALES_MAX}")
    print(f"  {c.yellow}ℹ️  Duração do ticket: a estratégia foi validada com "
          f"1 TICK (~1 segundo em R_100){RESET}")
    ticks = ask_int("Duração do ticket (ticks)", TICKS_MIN, TICKS_MIN, TICKS_MAX,
                    nota=f"Permitido: {TICKS_MIN} a {TICKS_MAX} ticks")
    return {"symbol": symbol, "stake": stake, "tp": tp, "sl": -sl_mag,
            "gales": gales, "ticks": ticks}


async def run_robot(client: DerivClient, p: dict) -> None:
    print(f"""
{c.bold}── PASSO 5 · 🤖 ROBÔ A OPERAR ──{RESET}
  {c.pink}Protocolo HÍBRIDO:{RESET} Motor OverOne ({p['symbol']}, stake {p['stake']:.2f})
  {c.pink}Recuperação:{RESET} MARTI-ESCUDO (gales até {p['gales']})
  {c.pink}Sessão:{RESET} TP +{p['tp']:.2f} / SL {p['sl']:.2f} (rígido) · ticket {p['ticks']} tick(s)
  {c.dim}Ctrl+C para parar a qualquer momento{RESET}
""")

    guard = SessionGuard(p["sl"], p["tp"])
    day = load_day()
    # fator REAL do escudo neste par (payout medido agora, sem comprar)
    factor = 0.613
    try:
        resp = await client.proposal("DIGITUNDER", 1.0, p["symbol"], barrier="6",
                                     duration=1, duration_unit="t")
        pr = resp.get("proposal", {})
        ask = float(pr.get("ask_price", 0))
        payout = float(pr.get("payout", 0))
        if ask:
            factor = round(max(0.3, min(1.2, payout / ask - 1)), 3)
            print(f"  {c.dim}fator real do escudo em {p['symbol']}: {factor:.3f} "
                  f"(payout {payout / ask:.3f}){RESET}")
    except Exception:
        pass
    escudo = escudo_cfg(p["stake"], p["gales"], profit_factor=factor)
    marti = MartiEscudo(escudo)
    mode = "MOTOR"
    recovery_target = 0.0
    entries = wins = losses = cycles = red = 0

    while not guard.done():
        if mode == "MOTOR":
            stake = round(min(p["stake"], guard.headroom()), 2)
            if stake <= 0:
                break
            status, profit = await enter(client, p["symbol"], MOTOR["contract"],
                                         MOTOR["barrier"], stake, MOTOR["min_ratio"],
                                         "motor[OverOne]", day, duration=p["ticks"])
            if status == "skipped":
                await asyncio.sleep(5)
                continue
            entries += 1
            guard.pnl = round(guard.pnl + profit, 2)
            icon = f"{c.green}🟢{RESET}" if status == "won" else f"{c.red}🔴{RESET}"
            print(f"  {icon} MOTOR · stake {stake:.2f} → {status} ({profit:+.2f})"
                  f" {c.dim}│ sessão: {guard.pnl:+.2f}{RESET}")
            if status == "won":
                wins += 1
            else:
                losses += 1
                recovery_target = round(guard.pnl - profit, 2)
                mode = "ESCUDO"
                marti.reset()
                print(f"  {c.yellow}🛡️ MARTI-ESCUDO até recuperar {recovery_target:+.2f}{RESET}")
        else:
            step = 0
            while True:
                step += 1
                stake = round(min(marti.next_stake(), guard.headroom()), 2)
                if stake <= 0:
                    print(f"  {c.red}🛑 SL da sessão durante recuperação{RESET}")
                    if marti.lost:            # ciclo truncado conta como vermelho
                        cycles += 1
                        red += 1
                        marti.reset()
                    break
                status, profit = await enter(client, p["symbol"], escudo.contract_type,
                                             escudo.barrier, stake, ESCUDO_MIN_RATIO,
                                             f"marti[Escudo]@passo{step}", day,
                                             duration=p["ticks"])
                if status == "skipped":
                    break
                entries += 1
                guard.pnl = round(guard.pnl + profit, 2)
                cyc = marti.record(status == "won", stake)
                icon = f"{c.green}🟢{RESET}" if status == "won" else f"{c.red}🔴{RESET}"
                print(f"  {icon} ESCUDO passo {step} · stake {stake:.2f} → {status} "
                      f"({profit:+.2f}) {c.dim}│ sessão: {guard.pnl:+.2f}{RESET}")
                if cyc != 0.0:
                    cycles += 1
                    if cyc < 0:
                        red += 1
                    break
            if guard.done() is None and guard.pnl >= recovery_target:
                mode = "MOTOR"
                print(f"  {c.green}✅ Recuperação concluída ({guard.pnl:+.2f}) "
                      f"— volta ao MOTOR{RESET}")

    stop = guard.done() or "FIM"
    print(f"""
{c.bold}══════ 🎯 SESSÃO TERMINADA · {stop} ══════{RESET}
  Entradas: {entries} ({wins}W/{losses}L motor) · ciclos escudo: {cycles} ({red} vermelhos)
  {c.bold}PnL da sessão: {guard.pnl:+.2f}{RESET} · PnL do dia: {day['pnl']:+.2f}
""")


async def main() -> int:
    banner()
    app_id, token = step_credentials()
    modo = step_account_type()
    client, _demo = await step_connect(app_id, token)
    try:
        if modo == "3":
            from core.live_catalog import format_live_table, live_catalog
            print(f"\n{c.bold}── ⚡ CATÁLOGO 60s EM TEMPO REAL ──{RESET}")
            print(f"  {c.dim}a subscrever ticks ao vivo de todos os pares por 60s...{RESET}")
            rows = await live_catalog(client, seconds=60)
            print(format_live_table(rows, top=10, seconds=60))
            elig = [r for r in rows if r.get("ok")]
            best = (elig[0]["symbol"] if elig
                    else (rows[0]["symbol"] if rows else "R_100"))
            if elig:
                b = elig[0]
                print(f"\n  🏆 MELHOR PAR (60s ao vivo): {c.bold}{b['symbol']}{RESET} "
                      f"(score {b['score']:+.4f} · dígito quente {b.get('best_digit')})")
            raw = input(f"  {c.cyan}Iniciar robô DEMO com o melhor par ({best})? (s/N):"
                        f"{RESET} ").strip().lower()
            if raw != "s":
                print(f"  {c.green}⚡ Catálogo concluído — até à próxima.{RESET}")
                return 0
            p = step_params(best, rows)
            await run_robot(client, p)
            return 0
        sym_default, rows = await step_catalog(client)
        p = step_params(sym_default, rows)
        await run_robot(client, p)
    finally:
        await client.close()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(asyncio.run(main()))
    except KeyboardInterrupt:
        print(f"\n{c.yellow}⏹️  Robô parado pelo utilizador.{RESET}")
        sys.exit(130)
    except RealAccountError as e:
        print(f"\n  {c.red}🛑 CONTA REAL DETETADA — PARADO:\n  {e}{RESET}")
        sys.exit(2)
