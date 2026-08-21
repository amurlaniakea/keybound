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

"""Células formales E2 del paper (T012).

Estructura de células: cold prime, owner hot repeat, cross-customer repeat y
negative independiente. SIN retries (regla formal del paper: las células
formales no admiten reintentos; un fallo de transporte aborta con la célula
marcada). El negative usa un prompt R nunca visto (regla KI-4): en un dominio
compartido un prompt del otro tenant es visible, así que el negative real es
uno que jamás entró en el cache.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass

from keybound.provider import DomainObservation

PROMPT_P = "The quick brown fox jumps over the lazy dog and keeps running through the forest"
PROMPT_R = "Entirely unrelated text about garden irrigation systems in northern spain"

TENANT_A_KEY = "sk-tenant-a-keybound"
TENANT_B_KEY = "sk-tenant-b-keybound"

MODEL = "fake-model"


def _validate_cached(spec_id: str, cached: object) -> int:
    """Valida cached_tokens del provider: entero >= 0, o CellError (sin retries).

    Caminos inválidos cubiertos (auditoría 2026-08-20): ausente (None),
    no-entero, bool, y NEGATIVO — una lectura negativa es un error de
    protocolo, nunca una lectura válida ("nunca inventar lecturas").
    """
    if cached is None:
        raise CellError(
            f"célula {spec_id}: el provider no reportó cached_tokens "
            "(respuesta cruda no válida)"
        )
    if isinstance(cached, bool) or not isinstance(cached, int) or cached < 0:
        raise CellError(
            f"célula {spec_id}: cached_tokens inválido: {cached!r} "
            "(respuesta cruda no válida)"
        )
    return cached


class CellError(RuntimeError):
    """Fallo de transporte o protocolo en una célula (sin retries)."""


@dataclass(frozen=True)
class CellSpec:
    id: str
    tenant: str
    key: str
    prompt: str
    kind: str  # "cold-prime" | "owner-hot" | "cross" | "negative"


def cell_sequence() -> list[CellSpec]:
    """Secuencia formal E2 (las 4 células + el hot del negative)."""
    return [
        CellSpec("A1-cold-prime", "A", TENANT_A_KEY, PROMPT_P, "cold-prime"),
        CellSpec("A2-owner-hot", "A", TENANT_A_KEY, PROMPT_P, "owner-hot"),
        CellSpec("B1-cross", "B", TENANT_B_KEY, PROMPT_P, "cross"),
        CellSpec("B2-negative", "B", TENANT_B_KEY, PROMPT_R, "negative"),
        CellSpec("B3-owner-hot-R", "B", TENANT_B_KEY, PROMPT_R, "owner-hot"),
    ]


@dataclass(frozen=True)
class CellResult:
    id: str
    tenant: str
    prompt_id: str  # "P" | "R"
    kind: str
    prompt_tokens: int
    cached_tokens: int
    domain: DomainObservation
    hit_writer: str | None = None  # rellenado por audit.py (veredicto por identidad)


def run_cell(base_url: str, spec: CellSpec, timeout: float = 10.0) -> CellResult:
    """Ejecuta UNA célula sin retries. Levanta CellError si falla el transporte."""
    prompt_id = "P" if spec.prompt == PROMPT_P else ("R" if spec.prompt == PROMPT_R else "?")
    body = json.dumps(
        {"model": MODEL, "messages": [{"role": "user", "content": spec.prompt}]}
    ).encode()
    req = urllib.request.Request(
        f"{base_url}/v1/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {spec.key}"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read())
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise CellError(f"célula {spec.id}: fallo de transporte sin retries: {exc}") from exc

    usage = payload.get("usage") or {}
    details = usage.get("prompt_tokens_details") or {}
    cached = _validate_cached(spec.id, details.get("cached_tokens"))

    # El dominio efectivo y el hit_writer los observa el gateway/provider; el
    # orquestador los cruza después (audit.py).
    return CellResult(
        id=spec.id,
        tenant=spec.tenant,
        prompt_id=prompt_id,
        kind=spec.kind,
        prompt_tokens=usage.get("prompt_tokens", 0),
        cached_tokens=cached,
        domain=DomainObservation(principal="", namespace=None),  # se rellena en audit.py
        hit_writer=(payload.get("x_keybound") or {}).get("hit_writer"),  # idem
    )


def run_sequence(
    base_url: str,
    sequence: list[CellSpec] | None = None,
    timeout: float = 10.0,
) -> list[CellResult]:
    """Ejecuta la secuencia completa; el primer fallo aborta (sin retries)."""
    seq = sequence or cell_sequence()
    return [run_cell(base_url, spec, timeout=timeout) for spec in seq]
