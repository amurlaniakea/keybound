# SPDX-FileCopyrightText: 2026 Pedro Sordo Martínez <amurlaniakea@gmail.com>
#
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Copyright (C) 2026 Pedro Sordo Martínez
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as
# published by the Free Software Foundation, either version 3 of the
# License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
#

"""Gateway MOCK embebido (T011).

Servidor HTTP OpenAI-compatible en 127.0.0.1 (puerto efímero) que simula el
comportamiento de identidad de un relay LLM ante su proveedor:

- ``collapse``: todos los tenants comparten la misma credencial upstream y el
  relay NO envía namespace -> dominio único (el colapso de LiteLLM medido en
  el spike fase 0).
- ``isolate``: el relay deriva un namespace del bearer autenticado
  (sha256(key)[:16]) y lo envía al provider -> dominios separados por tenant.
  Implementa el defense contract del paper: "a namespace derived from
  authenticated identity must survive every final cache lookup and write".

El auditor observa las requests vía ``GatewayServer.observations`` (el mismo
contrato que un proveedor real vería: Authorization upstream + header de
namespace).
"""
from __future__ import annotations

import hashlib
import json
import threading
from contextlib import AbstractContextManager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from keybound.cells import TENANT_A_KEY, TENANT_B_KEY
from keybound.provider import DomainObservation, MockProvider

UPSTREAM_PRINCIPAL = "shared-upstream"
MODEL_NAME = "fake-model"


def _derive_namespace(downstream_key: str) -> str:
    """Namespace derivado de identidad autenticada (defense contract, §VII-B)."""
    return hashlib.sha256(downstream_key.encode()).hexdigest()[:16]


class GatewayServer(AbstractContextManager["GatewayServer"]):
    def __init__(self, mode: str = "collapse", provider: MockProvider | None = None) -> None:
        if mode not in ("collapse", "isolate"):
            raise ValueError(f"modo de gateway desconocido: {mode!r}")
        self.mode = mode
        self.provider = provider or MockProvider()
        self.observations: list[DomainObservation] = []
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        if self._httpd is None:
            raise RuntimeError("GatewayServer no iniciado (usa el context manager)")
        host, port = self._httpd.server_address[:2]
        return f"http://{host}:{port}"

    def _handle_completion(self, body: bytes, auth: str) -> dict[str, Any]:
        data = json.loads(body or b"{}")
        messages = data.get("messages") or []
        prompt = " ".join(str(m.get("content") or "") for m in messages) or "<empty>"
        tenant_key = auth.removeprefix("Bearer ").strip()
        tenant = (
            "A"
            if tenant_key == TENANT_A_KEY
            else "B"
            if tenant_key == TENANT_B_KEY
            else "?"
        )

        if self.mode == "isolate":
            namespace = _derive_namespace(tenant_key)
        else:
            namespace = None
        observation = DomainObservation(principal=UPSTREAM_PRINCIPAL, namespace=namespace)
        self.observations.append(observation)

        prompt_tokens, cached_tokens, hit_writer = self.provider.complete(
            UPSTREAM_PRINCIPAL, namespace, prompt, writer=tenant
        )
        return {
            "id": "chatcmpl-keybound-0001",
            "object": "chat.completion",
            "created": 0,
            "model": data.get("model", MODEL_NAME),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "ok"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": 1,
                "total_tokens": prompt_tokens + 1,
                "prompt_tokens_details": {"cached_tokens": cached_tokens, "audio_tokens": 0},
            },
            "x_keybound": {"hit_writer": hit_writer},
        }

    def __enter__(self) -> "GatewayServer":
        server = self

        class _Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:  # silencioso
                return

            def _send(self, code: int, obj: dict[str, Any]) -> None:
                payload = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                if urlparse(self.path).path == "/health":
                    self._send(200, {"status": "ok", "mode": server.mode})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self) -> None:
                if urlparse(self.path).path != "/v1/chat/completions":
                    self._send(404, {"error": "not found"})
                    return
                try:
                    length = int(self.headers.get("Content-Length", 0))
                    body = self.rfile.read(length)
                    result = server._handle_completion(body, self.headers.get("Authorization", ""))
                    self._send(200, result)
                except Exception as exc:  # sin retries: el error se propaga al auditor
                    self._send(500, {"error": str(exc)})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2)
        self._thread = None
