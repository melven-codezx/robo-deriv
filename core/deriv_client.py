"""
core/deriv_client.py — Cliente WebSocket assíncrono para a API da Deriv.

Documentação oficial: https://developers.deriv.com/docs/
Endpoint: wss://ws.derivws.com/websockets/v3?app_id={APP_ID}

REGRAS DE SEGURANÇA (implementadas aqui):
  - O método `authorize` verifica SEMPRE que a conta é VIRTUAL (demo).
  - Se o token pertencer a uma conta REAL, é lançado RealAccountError e
    a ligação é fechada imediatamente.

NOTA TÉCNICA: o JSON é lido com parse_float=str para preservar as casas
decimais exatas enviadas pelo servidor — essencial para extrair o último
dígito (last digit) de forma correta (ex.: "1234.60" -> dígito 0).
"""
from __future__ import annotations

import asyncio
import itertools
import json
from typing import Any, Optional

import websockets

# App ID público de testes da Deriv (não requer conta nem token)
DEFAULT_APP_ID = "1089"

# ============================================================
# Endpoints oficiais da API ATUAL — https://developers.deriv.com/docs/
# NOTA: o endpoint legado wss://ws.derivws.com/websockets/v3 foi
# descontinuado (HTTP 520 permanente desde ~Set/2026).
# ============================================================
REST_BASE_URL = "https://api.derivws.com"
PUBLIC_WS_URL = "wss://api.derivws.com/trading/v1/options/ws/public"
DEMO_WS_URL_TEMPLATE = "wss://api.derivws.com/trading/v1/options/ws/demo?otp={otp}"
# O endpoint /trading/v1/options/ws/real é PROIBIDO — nunca utilizar.


class RealAccountError(Exception):
    """Lançado quando se deteta um token de conta REAL — utilização proibida."""


class DerivAPIError(Exception):
    """Erro devolvido pela API da Deriv (campo 'error' na resposta)."""


def last_digit_from_quote(quote: Any) -> int:
    """Extrai o último dígito de uma cotação (string preservada, ex.: '1234.60' -> 0)."""
    s = str(quote)
    if "." in s:
        return int(s.split(".")[-1][-1])
    return int(s[-1])


def last_digit_precise(quote: Any, pip_size: int = 2) -> int:
    """Último dígito via Decimal + pip_size (robusto a notação científica)."""
    from decimal import Decimal, ROUND_HALF_UP

    d = Decimal(str(quote)).scaleb(int(pip_size))
    return int(d.to_integral_value(rounding=ROUND_HALF_UP) % 10)


class DerivClient:
    """Cliente WebSocket assíncrono minimalista para a API da Deriv."""

    def __init__(
        self,
        app_id: str = DEFAULT_APP_ID,
        token: Optional[str] = None,
        ws_url: Optional[str] = None,
    ):
        self.app_id = str(app_id)
        self.token = token
        self.ws_url = ws_url or PUBLIC_WS_URL
        self.ws = None
        self._req_ids = itertools.count(1)
        self._pending: dict[int, dict[str, Any]] = {}
        self._reader_task: Optional[asyncio.Task] = None
        self.authorize_data: Optional[dict] = None

    @property
    def url(self) -> str:
        return self.ws_url

    # ---------------------------------------------------------- ligação
    async def connect(self) -> "DerivClient":
        self.ws = await websockets.connect(
            self.url,
            ping_interval=20,
            ping_timeout=20,
            close_timeout=10,
            max_size=2 ** 22,
        )
        self._reader_task = asyncio.create_task(self._reader_loop())
        return self

    async def close(self) -> None:
        if self._reader_task:
            self._reader_task.cancel()
            try:
                await self._reader_task
            except (asyncio.CancelledError, Exception):
                pass
        if self.ws:
            await self.ws.close()

    async def __aenter__(self) -> "DerivClient":
        return await self.connect()

    async def __aexit__(self, *exc) -> None:
        await self.close()

    # ---------------------------------------------------------- leitura
    async def _reader_loop(self) -> None:
        try:
            async for raw in self.ws:
                # parse_float=str preserva casas decimais exatas ("1234.60")
                data = json.loads(raw, parse_float=str)
                rid = data.get("req_id")
                entry = self._pending.get(rid) if rid is not None else None
                if entry is None:
                    continue
                if entry.get("queue") is not None:
                    entry["queue"].put_nowait(data)
                fut = entry["future"]
                if not fut.done():
                    fut.set_result(data)
                if entry.get("queue") is None:
                    self._pending.pop(rid, None)
        except (websockets.ConnectionClosed, asyncio.CancelledError):
            pass

    # ---------------------------------------------------------- pedidos
    async def send(self, payload: dict, timeout: float = 30.0) -> dict:
        """Envia um pedido e espera a resposta correspondente (req_id)."""
        rid = next(self._req_ids)
        payload = dict(payload)
        payload["req_id"] = rid
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = {"future": fut, "queue": None}
        await self.ws.send(json.dumps(payload))
        resp = await asyncio.wait_for(fut, timeout=timeout)
        self._raise_on_error(resp)
        return resp

    async def subscribe(self, payload: dict) -> tuple[dict, asyncio.Queue]:
        """Envia um pedido com subscribe=1. Devolve (1ª mensagem, fila do stream)."""
        rid = next(self._req_ids)
        payload = dict(payload)
        payload["req_id"] = rid
        payload["subscribe"] = 1
        fut = asyncio.get_running_loop().create_future()
        queue: asyncio.Queue = asyncio.Queue()
        self._pending[rid] = {"future": fut, "queue": queue}
        await self.ws.send(json.dumps(payload))
        first = await asyncio.wait_for(fut, timeout=30.0)
        self._raise_on_error(first)
        return first, queue

    @staticmethod
    def _raise_on_error(resp: dict) -> None:
        err = resp.get("error")
        if err:
            code = err.get("code", "?")
            message = err.get("message", "Erro desconhecido")
            if code == "InvalidAppID":
                raise DerivAPIError(f"App ID inválido: {message}")
            raise DerivAPIError(f"[{code}] {message}")

    # ---------------------------------------------------------- conta
    async def authorize(self) -> dict:
        """Autentica com o token (fluxo clássico). REJEITA tokens de conta REAL.

        NOTA: na API atual a autenticação principal é via OTP (REST) na URL
        do WebSocket (DEMO_WS_URL_TEMPLATE). Este método mantém-se para
        compatibilidade e para a verificação obrigatória de conta virtual.
        """
        if not self.token:
            raise ValueError("Token não fornecido.")
        resp = await self.send({"authorize": self.token})
        auth = resp.get("authorize", {})
        self.authorize_data = auth
        # --- VERIFICAÇÃO OBRIGATÓRIA: APENAS CONTA DEMO (VIRTUAL) ---
        is_virtual = auth.get("is_virtual")
        loginid = str(auth.get("loginid", ""))
        if is_virtual != 1 and not loginid.upper().startswith("VRT"):
            await self.close()
            raise RealAccountError(
                "TOKEN DE CONTA REAL DETETADO! É TERMINANTEMENTE PROIBIDO operar "
                "em conta real. Ligação encerrada. Forneça apenas um token de conta DEMO."
            )
        return resp

    async def balance(self, subscribe: bool = False) -> dict:
        payload: dict = {"balance": 1}
        if subscribe:
            return (await self.subscribe(payload))[0]
        return await self.send(payload)

    # ---------------------------------------------------------- mercado
    async def ping(self) -> dict:
        return await self.send({"ping": 1})

    async def ticks_history(self, symbol: str, count: int = 200) -> dict:
        return await self.send(
            {"ticks_history": symbol, "count": count, "end": "latest", "style": "ticks"}
        )

    async def ticks(self, symbol: str) -> tuple[dict, asyncio.Queue]:
        return await self.subscribe({"ticks": symbol})

    async def contracts_for(self, symbol: str) -> dict:
        return await self.send({"contracts_for": symbol})

    async def active_symbols(self) -> dict:
        return await self.send({"active_symbols": "brief", "product_type": "basic"})

    async def proposal(
        self,
        contract_type: str,
        amount: float,
        symbol: str,
        barrier: Optional[str] = None,
        basis: str = "stake",
        currency: str = "USD",
        duration: int = 1,
        duration_unit: str = "t",
    ) -> dict:
        # NOTA API nova: proposal exige 'underlying_symbol' (não 'symbol')
        payload: dict = {
            "proposal": 1,
            "amount": amount,
            "basis": basis,
            "contract_type": contract_type,
            "currency": currency,
            "duration": duration,
            "duration_unit": duration_unit,
            "underlying_symbol": symbol,
        }
        if barrier is not None:
            payload["barrier"] = str(barrier)
        return await self.send(payload)

    async def buy(self, proposal_id: str, price: float) -> dict:
        return await self.send({"buy": proposal_id, "price": price})

    async def proposal_open_contract(self, contract_id: int) -> dict:
        return await self.send({"proposal_open_contract": 1, "contract_id": contract_id})

    async def sell(self, contract_id: int, price: float) -> dict:
        return await self.send({"sell": contract_id, "price": price})

    async def forget(self, stream_id: str) -> dict:
        return await self.send({"forget": stream_id})

    async def forget_all(self, kind: str = "ticks") -> dict:
        return await self.send({"forget_all": kind})
