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


class MockProvider:
    """Provider sintético con cache por dominio (sin red, determinista).

    El dominio efectivo es ``(principal, namespace)`` serializado. El lookup
    ocurre ANTES del write (las células formales del paper no admiten retries
    y el orden lookup→write define la lectura del mismo request).
    """

    def __init__(self) -> None:
        self._cache: dict[str, list[str]] = {}
        self.observations: list[DomainObservation] = []

    def _domain_key(self, principal: str, namespace: str | None) -> str:
        return repr([principal, namespace])

    def complete(
        self,
        principal: str,
        namespace: str | None,
        prompt: str,
    ) -> tuple[int, int]:
        """Devuelve (prompt_tokens, cached_tokens) para el request.

        Registra la observación del dominio efectivo para que el auditor la
        recolecte después (sin duplicar estado).
        """
        self.observations.append(DomainObservation(principal=principal, namespace=namespace))
        domain = self._domain_key(principal, namespace)
        n_tokens = approx_tokens(prompt)
        pool = self._cache.get(domain, [])

        cached = 0
        for prev in pool:
            if prompt == prev:
                cached = n_tokens
                break
            if _word_prefix_overlap(prev, prompt):
                cached = min(n_tokens, approx_tokens(prev))
                break

        self._cache.setdefault(domain, []).append(prompt)
        return n_tokens, cached

    def reset(self) -> None:
        self._cache.clear()
        self.observations.clear()
