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

"""Contrato del provider y mock configurable (T010).

El mock modela el contrato de cache del proveedor del paper KeyPooling
(arXiv:2608.17485): el dominio de cache = (principal autenticado, namespace).
Si el relay no envía namespace, dos tenants bajo la misma credencial upstream
colapsan al mismo dominio y comparten cache (vector del paper).

La aproximación de tokens es 1 token por palabra (documentada; suficiente para
detectar cached > 0 vs cached == 0 en las células formales E2). NO es una
calibración de ningún proveedor real (KI-3).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DomainObservation:
    """Identidad de cache efectiva que un request presenta al provider."""

    principal: str
    namespace: str | None


def approx_tokens(text: str) -> int:
    """Aproximación 1 token por palabra (máx. 1). Documentada en spec/plan."""
    return max(1, len(re.findall(r"\S+", text)))


def _word_prefix_overlap(a: str, b: str) -> bool:
    """¿``a`` y ``b`` comparten un prefijo de PALABRAS (no de caracteres)?

    El cache real de los providers opera sobre tokens (BPE), no caracteres:
    "the quick brown" NO es prefijo de "the quick brownie fox" (brown !=
    brownie). Comparar substrings char-level produce falsos positivos de
    cache (bug cazado en auditoría 2026-08-20, test de regresión incluido).
    """
    aw = a.split()
    bw = b.split()
    return bw[: len(aw)] == aw or aw[: len(bw)] == bw


@dataclass(frozen=True)
class ProviderEvent:
    """Registro de una request procesada (para el veredicto por IDENTIDAD).

    ``hit_writer`` es el tenant que escribió la entrada de cache que produjo
    el hit (None si la lectura fue cold). El veredicto del auditor es
    agnóstico al kind de la célula: un leak real es cualquier lectura con
    cached>0 cuyo hit_writer != tenant del lector.
    """

    reader: str
    prompt: str
    cached_tokens: int
    hit_writer: str | None


class MockProvider:
    """Provider sintético con cache por dominio (sin red, determinista).

    El dominio efectivo es ``(principal, namespace)`` serializado. El pool de
    cada dominio trackea QUIÉN escribió cada entrada (``(prompt, writer)``)
    para que el auditor pueda detectar el leak por identidad real (camino b,
    auditoría 2026-08-20): un leak es una lectura con cached>0 cuyo escritor
    es un tenant distinto del lector, sea cual sea el kind de la célula.
    """

    def __init__(self) -> None:
        self._cache: dict[str, list[tuple[str, str]]] = {}
        self.observations: list[DomainObservation] = []
        self.events: list[ProviderEvent] = []

    def _domain_key(self, principal: str, namespace: str | None) -> str:
        return repr([principal, namespace])

    @staticmethod
    def _find_hit(
        pool: list[tuple[str, str]], prompt: str, n_tokens: int
    ) -> tuple[int, str | None]:
        """(cached_tokens, writer_de_la_entrada_que_dio_hit | None si cold)."""
        for prev_prompt, prev_writer in pool:
            if prompt == prev_prompt:
                return n_tokens, prev_writer
            if _word_prefix_overlap(prev_prompt, prompt):
                return min(n_tokens, approx_tokens(prev_prompt)), prev_writer
        return 0, None

    def complete(
        self,
        principal: str,
        namespace: str | None,
        prompt: str,
        writer: str | None = None,
    ) -> tuple[int, int, str | None]:
        """Devuelve (prompt_tokens, cached_tokens, hit_writer).

        ``writer`` es la identidad downstream que emite el request (el tenant
        del relay). El lookup ocurre ANTES del write (las células formales no
        admiten retries). Registra la observación del dominio efectivo y un
        ProviderEvent para el veredicto por identidad.
        """
        self.observations.append(DomainObservation(principal=principal, namespace=namespace))
        domain = self._domain_key(principal, namespace)
        n_tokens = approx_tokens(prompt)
        pool = self._cache.get(domain, [])

        cached, hit_writer = self._find_hit(pool, prompt, n_tokens)

        self._cache.setdefault(domain, []).append((prompt, writer))
        self.events.append(
            ProviderEvent(
                reader=writer or "?",
                prompt=prompt,
                cached_tokens=cached,
                hit_writer=hit_writer,
            )
        )
        return n_tokens, cached, hit_writer

    def reset(self) -> None:
        self._cache.clear()
        self.observations.clear()
        self.events.clear()
