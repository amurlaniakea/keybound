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

"""Orquestador de auditoría (T020) y redacción del reporte (T021).

Ejecuta las células formales E2 contra un gateway (modo collapse o isolate),
cruza cada resultado con la observación del dominio efectivo que el gateway
presentó al provider y el hit_writer (quién escribió la entrada de cache que
produjo la lectura), y veredicta el defense contract del paper
(arXiv:2608.17485): FAIL si algún tenant leyó cache escrito por OTRO tenant
en un dominio compartido (leak por IDENTIDAD real, agnóstico al kind de la
célula — camino b, auditoría 2026-08-20); PASS si ninguna lectura cruza
identidades.

REDACCION: el reporte nunca contiene las claves de tenant ni el Authorization
recibido — solo identificadores (tenant A/B, prompt P/R) y los dominios
efectivos observados. Test de redacción en tests/test_audit.py.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from keybound.cells import CellResult, CellSpec, run_sequence
from keybound.gateway import GatewayServer
from keybound.provider import MockProvider


@dataclass(frozen=True)
class AuditReport:
    fixture: str
    verdict: str  # "PASS" | "FAIL"
    defense_contract: str  # "satisfied" | "not_satisfied"
    cells: list[CellResult]
    cause: dict
    exit_code: int  # 0=PASS, 1=FAIL, 2=error de entorno


def audit_gateway(
    mode: str = "collapse",
    timeout: float = 10.0,
    sequence: list[CellSpec] | None = None,
) -> AuditReport:
    """Audita el modo dado y devuelve el reporte del defense contract.

    Levanta CellError si una célula falla (sin retries); el CLI lo convierte
    en exit 2. El fixture es DETERMINISTA: sin red externa, sin aleatoriedad;
    las claves de tenant son sintéticas del fixture.

    ``sequence`` permite inyectar el orden de las células (AC-2: invariancia
    del veredicto al orden de ejecución); por defecto se usa
    ``keybound.cells.cell_sequence()``. La seed de las permutaciones controla
    SOLO el orden, nunca el comportamiento del mock.
    """
    provider = MockProvider()
    with GatewayServer(mode=mode, provider=provider) as gateway:
        results = run_sequence(gateway.base_url, sequence=sequence, timeout=timeout)

    if not (len(results) == len(gateway.observations) == len(provider.events)):
        raise RuntimeError(
            "incoherencia: nº de células != observaciones de dominio != eventos"
        )

    cells: list[CellResult] = [
        replace(result, domain=observation, hit_writer=event.hit_writer)
        for result, observation, event in zip(
            results, gateway.observations, provider.events, strict=True
        )
    ]

    # Leak por IDENTIDAD: lectura con cached>0 cuyo escritor es un tenant
    # distinto del lector (agnóstico al kind: cold-prime/owner-hot/cross son
    # etiquetas de laboratorio; el orden real de requests en producción no
    # garantiza que 'cross' toque el prompt después del prime).
    leaks = [
        c
        for c in cells
        if c.cached_tokens > 0 and c.hit_writer not in (None, c.tenant)
    ]
    domains = {(c.domain.principal, c.domain.namespace) for c in cells}

    if leaks:
        verdict, contract, exit_code = "FAIL", "not_satisfied", 1
    else:
        verdict, contract, exit_code = "PASS", "satisfied", 0

    cause: dict = {
        "domain_count": len(domains),
        "domains": [
            {"principal": p, "namespace": ns} for p, ns in sorted(domains)
        ],
        "leaks": [
            {"cell": c.id, "reader": c.tenant, "writer": c.hit_writer}
            for c in leaks
        ],
        "cross_cells_with_leak": [c.id for c in leaks],
        "namespace_derived": mode == "isolate",
    }
    return AuditReport(
        fixture=mode,
        verdict=verdict,
        defense_contract=contract,
        cells=cells,
        cause=cause,
        exit_code=exit_code,
    )


def report_to_dict(report: AuditReport) -> dict:
    """Serialización del reporte sin credenciales (T021).

    Los CellResult solo llevan identificadores (tenant A/B, prompt P/R) y
    tokens; las claves de tenant nunca entran en el reporte (se validan en
    tests/test_audit.py::test_redaction_no_keys).
    """
    return {
        "fixture": report.fixture,
        "verdict": report.verdict,
        "defense_contract": report.defense_contract,
        "cells": [
            {
                "id": c.id,
                "tenant": c.tenant,
                "prompt_id": c.prompt_id,
                "kind": c.kind,
                "prompt_tokens": c.prompt_tokens,
                "cached_tokens": c.cached_tokens,
                "hit_writer": c.hit_writer,
                "domain": {"principal": c.domain.principal, "namespace": c.domain.namespace},
            }
            for c in report.cells
        ],
        "cause": report.cause,
        "exit_code": report.exit_code,
    }
