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
import os, runpy, sys, tempfile, urllib.request
# Android/Termux: /tmp NÃO existe -> usar TMPDIR ou a pasta atual
url = "https://bootstrap.pypa.io/get-pip.py"
p = None
for d in (tempfile.gettempdir(), os.getcwd()):
    try:
        p = os.path.join(d, "get-pip-robo.py")
        urllib.request.urlretrieve(url, p)
        break
    except OSError:
        p = None
if not p:
    raise SystemExit("Sem pasta temporária gravável")
sys.argv = [p, "--quiet"]
runpy.run_path(p, run_name="__main__")
PY
fi

echo "=== [3/4] A instalar dependências ==="
case "${PREFIX:-}" in
  *com.termux*)
    REQ="requirements-termux.txt"
    echo "    (Termux detetado — só dependências mínimas do robô)"
    .venv/bin/python -m pip install -r "$REQ" --quiet
    # também no python do sistema: permite correr `python scripts/robo.py`
    python3 -m pip install -r "$REQ" --quiet || true
    ;;
  *)
    REQ="requirements.txt"
    .venv/bin/python -m pip install -r "$REQ" --quiet
    ;;
esac

echo "=== [4/4] Verificação ==="
.venv/bin/python -c "import websockets, dotenv; print('✅ dependências OK')"

echo ""
echo "✅ Ambiente pronto!"
echo "   🤖 Robô:       .venv/bin/python scripts/robo.py   (ou: python scripts/robo.py)"
echo "   🔑 Credenciais: o robô pede o token e guarda em config/.env"
