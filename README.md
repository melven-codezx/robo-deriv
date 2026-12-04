# 🤖 Agente de Trading de Dígitos (Deriv) — CONTA DEMO

Autonomous trading agent for the Deriv **Digits** market, **demo account only**.

> 🤖 **ROBO DERIV · MARTI-ESCUDO v5** — terminal interativo para **Termux** (estética Grok-style).

## 📱 INSTALAR NO TERMUX
```bash
pkg update && pkg install python git
git clone https://github.com/melven-codezx/robo-deriv && cd robo-deriv
bash setup.sh
python scripts/robo.py        # 🤖 robô interativo (pergunta tudo)
```
O robô pergunta: **Token → Demo/Real/Catálogo 60s → Stake → TP → SL → Nº de gales (máx. 4)
→ Duração do ticket (ticks)** e arranca. O token pode ficar guardado em `config/.env`.

## 📊 DURAÇÃO DOS TICKETS
- **A estratégia usa tickets de 1 TICK** (~1 segundo em R_100): o contrato resolve no
  tique seguinte. Foi com 1 tick que tudo foi medido/testado (payouts reais incluídos).
- O robô permite 1–10 ticks, mas **apenas 1 tick é validado**.

## 🔑 CREDENCIAIS
- `config/.env` (a partir de `config/.env.example`): `DERIV_APP_ID`, `DERIV_TOKEN` (DEMO!), `DERIV_SYMBOL=R_100`
- **NUNCA faça commit do `.env`** — está no `.gitignore` e o robô grava-o com permissões 600.

## ⚠️ SEGURANÇA OBRIGATÓRIA
- **APENAS CONTA DEMO.** A opção "2 - Real" do menu **é bloqueada e o programa termina**;
  tokens de conta real são detetados e abortados. Payout Sniper ativo sempre.

## Quick start (dev)
```bash
cd ~/deriv-digits-agent
./setup.sh                                   # instala dependências
.venv/bin/python scripts/test_api_connection.py   # validação da API (sem conta)
.venv/bin/python scripts/setup_account.py         # configurar conta demo (OTP)
.venv/bin/python scripts/execute_demo.py --dry-run # validar sem comprar
.venv/bin/python scripts/execute_demo.py           # 🎯 1 trade/dia (Protocolo B+)
```

## 🎯 PROTOCOLO ATIVO: HÍBRIDO "OverOne + MARTI-ESCUDO" (pedido do Supervisor)
Comando: `scripts/execute_hybrid.py --tp 1.5 --sl -10` (sessões com TP/SL)
- **MOTOR:** OverOne (`DIGITOVER` 1, 80%) stake fixo 1.00
- **SÓ QUANDO PERDE:** ciclos MARTI-ESCUDO60 (escada 1.00→2.85→7.50→19.74)
  até recuperar o nível pré-perda → volta ao motor
- SL RÍGIDO: stakes cortados para nunca ultrapassar o SL (ao cêntimo)
- 1ª sessão (28/11/2026): **+1.68 (TP)** — motor 6W/1L, escudo recuperou com
  escada viva (2.85 → +1.75), 0 ciclos vermelhos

## 🛡️ Base da recuperação: MARTI-ESCUDO60 (martingale próprio de baixo capital)
Comando: `scripts/execute_marti.py [--until-target]` (ciclos até TP diário +5 / SL −25)
- **Design próprio** (não é o martingale clássico de Under 5):
  - Recuperação PARCIAL 75% (multiplicadores menores → menos capital)
  - Teto duro 4 passos: escada **1.00 → 2.85 → 7.50 → 19.74** (exposição máx. **31.09**)
  - Contrato **DIGITUNDER 6** (60% vitória, payout 1.613) — ciclo vermelho = 2.56%
  - Após ciclo vermelho: RESET + contra-rotação Under6 ↔ Over3
- Comparação (20 000 dias, TP +5 / SL −25): P(verde) **81.4%**, média **−1.05** (melhor),
  pior caso **−31.09** (vs −36.71 do clássico) — **16% menos capital**
- ⚖️ HONESTO: martingale NÃO cria EV — redistribui (muitos ciclos verdes, raros
  vermelhos). O EV do contrato (−3.2%) mantém-se.
- 1º ciclo real (28/11/2026): **VERDE +0.61** (1ª entrada, won)

## Protocolo anterior (disponível): execute_demo.py — OverOne/Differs 3×10/dia

## Segurança (regras absolutas)
- APENAS conta demo: verificação `account_type=="demo"` + URL `/ws/demo` + loginid não-`CR`
- `RealAccountError` aborta tudo se detetar conta real
- Token guardado apenas em `config/.env` (nunca em logs)

## Estrutura
```
config/.env          credenciais + gestão de risco
core/deriv_client.py cliente WebSocket (API nova api.derivws.com/trading/v1)
core/rest_api.py     REST (contas, OTP, reset demo)
core/risk.py         gestão de risco (stakes, stops)
core/backtester.py   backtest anti-lookahead + Monte Carlo
strategies/          DiffersGrinder, EvenOddFixed, StreakFade, HotDigitDiffers
scripts/             test_api_connection, setup_account, measure_payouts,
                     collect_digit_data, analyze_digits, run_backtest,
                     optimize_config, optimize_daily, optimize_day_structures,
                     execute_demo
data/                ticks, payouts, schemas oficiais, sessão
logs/trades.csv      registo de operações
reports/             relatórios
```

## Descobertas-chave (honestas)
1. Dígitos = ruído uniforme (χ² ok, sem memória serial) — sem padrões preditivos
2. Todos os EVs são negativos (margem da plataforma): Differs −1.9%, Even/Odd −4%, Matches −16.7%
3. Consistência vem de formato (90% dias verdes, perdas limitadas), NÃO de previsão
4. API migrou (Set/2026): `wss://ws.derivws.com/websockets/v3` está MORTO (HTTP 520);
   usar `wss://api.derivws.com/trading/v1/options/ws/public|demo?otp=...`
