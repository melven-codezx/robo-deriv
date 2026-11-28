#!/usr/bin/env bash
# ============================================================
# ROBO DERIV · MARTI-ESCUDO v5 — Setup (Termux + Linux)
# ============================================================
set -euo pipefail
cd "$(dirname "$0")"

echo "=== [1/4] A criar ambiente virtual (.venv) ==="
# Termux: o ensurepip pode falhar -> criar sem pip e fazer bootstrap
python3 -m venv .venv 2>/dev/null || python3 -m venv --without-pip .venv 2>/dev/null || true
if [ ! -x .venv/bin/python ]; then
    echo "❌ Não foi possível criar o ambiente virtual. Instale python: pkg install python"
    exit 1
fi

if [ -x .venv/bin/pip ] || [ -x .venv/bin/pip3 ]; then
    echo "=== [2/4] pip já presente ==="
else
    echo "=== [2/4] A instalar pip (bootstrap — Termux) ==="
    .venv/bin/python - <<'PY'
import urllib.request
urllib.request.urlretrieve("https://bootstrap.pypa.io/get-pip.py", "/tmp/get-pip-robo.py")
PY
    .venv/bin/python /tmp/get-pip-robo.py --quiet
fi

echo "=== [3/4] A instalar dependências ==="
case "${PREFIX:-}" in
  *com.termux*)
    REQ="requirements-termux.txt"
    echo "    (Termux detetado — só dependências mínimas do robô)"
    ;;
  *)
    REQ="requirements.txt"
    ;;
esac
.venv/bin/python -m pip install -r "$REQ" --quiet

echo "=== [4/4] Verificação ==="
.venv/bin/python -c "import websockets, dotenv; print('✅ dependências OK')"

echo ""
echo "✅ Ambiente pronto!"
echo "   🤖 Robô:       .venv/bin/python scripts/robo.py   (ou: python scripts/robo.py)"
echo "   🔑 Credenciais: o robô pede o token e guarda em config/.env"
