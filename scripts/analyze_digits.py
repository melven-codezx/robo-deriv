"""
ETAPA 4 (fase 1) — Análise estatística do mercado de Dígitos.

A partir de data/ticks_<SIMBOLO>.csv calcula:
  1. Distribuição de frequência dos dígitos + qui-quadrado (uniformidade)
  2. Par/ímpar, Over/Under por barrier, Matches/Differs
  3. Sequências (runs) de paridade e comprimentos de streak
  4. Correlação serial (lag-1 e lag-2) entre dígitos consecutivos
  5. Matriz de transição 10x10 (desvio face ao uniforme)
  6. Estabilidade temporal (frequências em janelas)
  7. Probabilidades teóricas e payouts de equilíbrio por contrato

Uso: .venv/bin/python scripts/analyze_digits.py [SIMBOLO]
"""
from __future__ import annotations

import csv
import math
import os
import sys
from collections import Counter

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")

SYMBOL = sys.argv[1] if len(sys.argv) > 1 else "R_100"

# Valores críticos do qui-quadrado (gl=9)
CHI2_CRIT = {0.05: 16.919, 0.01: 21.666, 0.001: 27.877}


def pearson(xs, ys) -> float:
    n = len(xs)
    if n < 3:
        return 0.0
    mx, my = sum(xs) / n, sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return num / (dx * dy) if dx and dy else 0.0


def sep(title: str) -> None:
    print(f"\n{'=' * 64}\n  {title}\n{'=' * 64}")


def main() -> None:
    path = os.path.join(DATA_DIR, f"ticks_{SYMBOL}.csv")
    if not os.path.exists(path):
        print(f"  ❌ {path} não existe — execute primeiro collect_digit_data.py")
        sys.exit(1)

    digits: list[int] = []
    epochs: list[int] = []
    with open(path) as f:
        for row in csv.DictReader(f):
            digits.append(int(row["digit"]))
            epochs.append(int(row["epoch"]))
    n = len(digits)
    print(f"  Símbolo: {SYMBOL} | Amostra: {n} ticks")
    span = epochs[-1] - epochs[0] if n else 0
    print(f"  Período: {span} s (~{span/3600:.1f} h) | Taxa: {n/max(span,1):.2f} ticks/s")

    # ---------------------------------------------------------- 1
    sep("1) DISTRIBUIÇÃO DE DÍGITOS + TESTE DE UNIFORMIDADE")
    counter = Counter(digits)
    expected = n / 10
    chi2 = sum((counter.get(d, 0) - expected) ** 2 / expected for d in range(10))
    print(f"  {'Dígito':<8}{'Obs.':<8}{'Esp.':<10}{'Freq.':<10}{'Desvio':<10}")
    for d in range(10):
        o = counter.get(d, 0)
        print(f"  {d:<8}{o:<8}{expected:<10.1f}{100*o/n:>6.1f}%   {100*(o-expected)/expected:>+7.1f}%")
    print(f"\n  Qui-quadrado: χ² = {chi2:.3f}  (gl=9)")
    for alpha, crit in CHI2_CRIT.items():
        verdict = "REJEITA uniforme" if chi2 > crit else "compatível com uniforme"
        print(f"    α={alpha:<6}: crítico={crit:<7} -> {verdict}")
    entropy = -sum((c/n) * math.log2(c/n) for c in counter.values() if c)
    print(f"  Entropia: {entropy:.4f} bits (máx. teórico = 3.3219)")

    # ---------------------------------------------------------- 2
    sep("2) PARIDADE, OVER/UNDER, MATCHES/DIFFERS")
    evens = sum(1 for d in digits if d % 2 == 0)
    print(f"  Par (Even):   {evens:>6} ({100*evens/n:.2f}%)   [teórico 50.00%]")
    print(f"  Ímpar (Odd):  {n-evens:>6} ({100*(n-evens)/n:.2f}%)   [teórico 50.00%]")
    print(f"\n  {'Barrier':<9}{'Over':<16}{'Under':<16}{'Igual':<12}{'P(Over)':<10}{'P(Under)':<10}")
    for b in range(10):
        over = sum(1 for d in digits if d > b)
        under = sum(1 for d in digits if d < b)
        eq = sum(1 for d in digits if d == b)
        print(f"  {b:<9}{over:<16}{under:<16}{eq:<12}"
              f"{over/n:<10.3f}{under/n:<10.3f}")
    print(f"\n  Matches (dígito exato):  P=1/10=0.100 | Differs: P=9/10=0.900")

    # ---------------------------------------------------------- 3
    sep("3) SEQUÊNCIAS (RUNS) DE PARIDADE")
    runs: list[tuple[str, int]] = []
    cur, cnt = None, 0
    for d in digits:
        p = "E" if d % 2 == 0 else "O"
        if p == cur:
            cnt += 1
        else:
            if cur:
                runs.append((cur, cnt))
            cur, cnt = p, 1
    if cur:
        runs.append((cur, cnt))
    lengths = [c for _, c in runs]
    print(f"  Nº de sequências: {len(runs)} | comprimento médio: {sum(lengths)/max(len(lengths),1):.3f}")
    dist = Counter(lengths)
    print(f"  {'Comprimento':<13}{'Obs.':<8}{'Freq.':<10}{'Teórico*':<10}")
    for L in sorted(dist)[:12]:
        print(f"  {L:<13}{dist[L]:<8}{dist[L]/len(runs):>7.1%}   {0.5**L:>8.1%}")
    print(f"  Maior sequência: {max(lengths)}  |  *teórico: P(L)=0.5^L (paridade justa)")
    long_streaks = [(i, p, c) for i, (p, c) in enumerate(runs) if c >= 6]
    print(f"  Sequências >=6: {len(long_streaks)} (esperado ~{len(runs)*0.5**6:.1f} por acaso)")

    # ---------------------------------------------------------- 4
    sep("4) CORRELAÇÃO SERIAL (o dígito seguinte é previsível?)")
    lag1 = pearson(digits[:-1], digits[1:])
    lag2 = pearson(digits[:-2], digits[2:])
    parities = [d % 2 for d in digits]
    p1 = pearson(parities[:-1], parities[1:])
    # erro padrão aproximado para r sob H0: 1/sqrt(n)
    se = 1 / math.sqrt(n)
    print(f"  Dígitos  lag-1: r = {lag1:+.4f}   (limite ±1.96*SE = ±{1.96*se:.4f})")
    print(f"  Dígitos  lag-2: r = {lag2:+.4f}")
    print(f"  Paridade lag-1: r = {p1:+.4f}")
    mem = "SEM memória detetável (mercado eficiente)" if abs(lag1) < 1.96 * se else "⚠️ PADRÃO potencialmente explorável"
    print(f"  Veredito: {mem}")

    # ---------------------------------------------------------- 5
    sep("5) MATRIZ DE TRANSIÇÃO (P[dígito seguinte | atual])")
    trans = [[0] * 10 for _ in range(10)]
    for a, b in zip(digits[:-1], digits[1:]):
        trans[a][b] += 1
    rows = [sum(r) for r in trans]
    print("      " + "".join(f"{j:>6}" for j in range(10)))
    max_dev = 0.0
    for i in range(10):
        line = f"  {i:>2}: "
        for j in range(10):
            p = trans[i][j] / rows[i] if rows[i] else 0
            dev = abs(p - 0.1)
            max_dev = max(max_dev, dev)
            line += f"{p*100:>5.1f}%"
        print(line)
    se_cell = math.sqrt(0.1 * 0.9 / max(min(rows), 1))
    print(f"\n  Desvio máximo de célula: {max_dev*100:.1f} pp "
          f"(SE célula ≈ {se_cell*100:.1f} pp) -> "
          f"{'normal (acaso)' if max_dev < 3*se_cell else '⚠️ investigar'}")

    # ---------------------------------------------------------- 6
    sep("6) ESTABILIDADE TEMPORAL (10 janelas)")
    w = n // 10
    print(f"  {'Janela':<10}{'Pares':<10}{'Dígito dominante':<20}{'Top freq.'}")
    for k in range(10):
        seg = digits[k * w:(k + 1) * w]
        c = Counter(seg)
        top = c.most_common(1)[0]
        e = sum(1 for d in seg if d % 2 == 0)
        print(f"  {k*w}-{(k+1)*w:<6}{100*e/len(seg):>6.1f}%   "
              f"dígito {top[0]} ({100*top[1]/len(seg):.1f}%)        {top[1]}")

    # ---------------------------------------------------------- 7
    sep("7) PROBABILIDADES E PAYOUTS DE EQUILÍBRIO (fair odds)")
    print("  Contrato      P(vitória)   Payout justo   Notas")
    print(f"  {'-'*13} {'-'*12} {'-'*14} {'-'*20}")
    rows7 = [
        ("Even / Odd", 0.50, "1/1"),
        ("Matches", 0.10, "9/1"),
        ("Differs", 0.90, "1/9"),
        ("Over 4", 0.50, "1/1"),
        ("Over 6", 0.30, "7/3"),
        ("Under 3", 0.30, "7/3"),
        ("Under 7", 0.70, "3/7"),
        ("Over 0", 0.90, "1/9"),
    ]
    for name, p, _ in rows7:
        fair = (1 - p) / p
        print(f"  {name:<13}{p:<13.2f}{fair:>10.3f}:1     "
              f"lucro justo por 1 unidade apostada")
    print("\n  ⚠️  NOTA HONESTA: os payouts reais da Deriv são inferiores aos justos")
    print("     (é assim que a plataforma tem margem). Qualquer estratégia vencedora")
    print("     consistente precisa de: (a) melhor contrato em EV, (b) gestão de risco")
    print("     rigorosa, (c) disciplina de stop-win/stop-loss diário.")
    print("     Os payouts reais serão medidos via propostas na conta demo (Etapa 4.2).")


if __name__ == "__main__":
    main()
