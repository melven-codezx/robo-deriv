#!/usr/bin/env bash
# ============================================================
# ETAPA 1 — Setup do ambiente do Agente de Dígitos (Deriv)
# Reinstala o venv e as dependências (executar sempre que o
# ambiente não estiver pronto — instalações não persistem).
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"

echo "=== [1/3] A criar ambiente virtual (.venv) ==="
python3 -m venv .venv

echo "=== [2/3] A atualizar pip ==="
.venv/bin/python -m pip install --upgrade pip --quiet

echo "=== [3/3] A instalar dependências (requirements.txt) ==="
.venv/bin/python -m pip install -r requirements.txt

echo ""
echo "✅ Ambiente pronto!"
echo "   Testar API (sem conta):  .venv/bin/python scripts/test_api_connection.py"
echo "   Configurar conta Demo:   copie config/.env.example para config/.env"
