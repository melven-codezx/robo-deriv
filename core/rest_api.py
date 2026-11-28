"""
core/rest_api.py — Cliente REST para a API de Options da Deriv.

Endpoints (https://developers.deriv.com/docs/options/):
  GET  /trading/v1/options/accounts             -> listar contas (demo e real)
  POST /trading/v1/options/accounts/{id}/otp    -> OTP + URL WebSocket (validade 120 s)
  POST /trading/v1/options/accounts/{id}/reset-demo-balance -> repor saldo demo

Autenticação (PAT): headers Authorization: Bearer <token> + Deriv-App-ID: <app_id>

SEGURANÇA: este módulo NUNCA acede ao endpoint /ws/real. As funções que
exigem conta demo fazem verificação estrita de account_type == "demo".
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Optional

REST_BASE_URL = "https://api.derivws.com"


class DerivRESTError(Exception):
    """Erro HTTP devolvido pela API REST da Deriv."""


class RealAccountError(Exception):
    """Lançado quando se deteta uma conta REAL — utilização proibida."""


class DerivREST:
    """Cliente REST minimalista (stdlib apenas — sem dependências extra)."""

    def __init__(self, app_id: str, token: str):
        self.app_id = str(app_id)
        self.token = str(token)

    # ---------------------------------------------------------- HTTP
    def _request(self, method: str, path: str, body: Optional[dict] = None) -> dict[str, Any]:
        url = REST_BASE_URL + path
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Deriv-App-ID": self.app_id,
            "Content-Type": "application/json",
        }
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            payload = e.read().decode("utf-8", errors="replace")
            try:
                err = json.loads(payload)
                msg = "; ".join(
                    f"{x.get('code')}: {x.get('message')}" for x in err.get("errors", [])
                ) or payload
            except Exception:
                msg = payload
            if e.code == 401:
                raise DerivRESTError(
                    f"HTTP 401 — autenticação falhou ({msg}).\n"
                    "  Verifique: (1) token PAT válido; (2) App ID do MESMO tipo de app\n"
                    "  (apps legados não funcionam na API nova); (3) escopos 'read'+'trade'."
                ) from e
            raise DerivRESTError(f"HTTP {e.code} em {method} {path}: {msg}") from e

    # ---------------------------------------------------------- contas
    def get_accounts(self) -> list[dict]:
        resp = self._request("GET", "/trading/v1/options/accounts")
        return resp.get("data", [])

    def get_demo_account(self) -> dict:
        """Devolve a conta DEMO ativa. REJEITA qualquer conta real (regra absoluta)."""
        accounts = self.get_accounts()
        demos = [
            a for a in accounts
            if a.get("account_type") == "demo" and a.get("status") == "active"
        ]
        if not demos:
            raise DerivRESTError(
                "Nenhuma conta DEMO ativa encontrada nesta autenticação.\n"
                "  A conta demo é criada automaticamente no registo da Deriv.\n"
                "  Se existir apenas conta real, NÃO iremos usá-la (proibido)."
        )
        acc = demos[0]
        # Verificação dupla de segurança
        if acc.get("account_type") != "demo":
            raise RealAccountError("Tentativa de usar conta REAL — OPERAÇÃO BLOQUEADA.")
        return acc

    # ---------------------------------------------------------- OTP / WS
    def get_demo_ws_url(self, account_id: str) -> str:
        """Obtém a URL WebSocket de DEMO com OTP embutido (validade 120 s, uso único)."""
        resp = self._request("POST", f"/trading/v1/options/accounts/{account_id}/otp")
        url = str(resp.get("data", {}).get("url", ""))
        if not url:
            raise DerivRESTError(f"Resposta OTP sem URL: {resp}")
        # --- VERIFICAÇÕES DE SEGURANÇA OBRIGATÓRIAS ---
        if "/ws/real" in url:
            raise RealAccountError(
                "O endpoint devolveu uma URL de CONTA REAL (/ws/real)!\n"
                "  OPERAÇÃO BLOQUEADA — este agente só opera em conta DEMO."
            )
        if "/ws/demo" not in url:
            raise DerivRESTError(f"URL WebSocket inesperada (não é /ws/demo): {url.split('?')[0]}")
        return url

    # ---------------------------------------------------------- demo utils
    def reset_demo_balance(self, account_id: str) -> dict:
        """Repor o saldo da conta demo (disponível na API para contas demo)."""
        if not account_id:
            raise ValueError("account_id obrigatório")
        return self._request(
            "POST", f"/trading/v1/options/accounts/{account_id}/reset-demo-balance"
        )
