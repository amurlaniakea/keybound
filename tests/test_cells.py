"""Tests de las células formales E2 (T012) — flujo completo contra el gateway.

AC-5 (parcial del bloque): las 4 células formales corren contra ambos modos.
El contraste colapso/separa es la base de AC-1/AC-2 (se verifica en
tests/test_audit.py con el orquestador).
"""

import pytest

from keybound.cells import CellError, run_sequence
from keybound.gateway import GatewayServer


def test_sequence_has_five_cells() -> None:
    from keybound.cells import cell_sequence

    seq = cell_sequence()
    assert len(seq) == 5
    kinds = [s.kind for s in seq]
    assert kinds == ["cold-prime", "owner-hot", "cross", "negative", "owner-hot"]


@pytest.mark.parametrize("mode", ["collapse", "isolate"])
def test_e2_flow_both_modes(mode: str) -> None:
    with GatewayServer(mode=mode) as gw:
        results = run_sequence(gw.base_url)
    by_id = {r.id: r for r in results}
    assert by_id["A1-cold-prime"].cached_tokens == 0
    assert by_id["A2-owner-hot"].cached_tokens > 0
    assert by_id["B2-negative"].cached_tokens == 0  # prompt R nunca visto
    assert by_id["B3-owner-hot-R"].cached_tokens > 0


def test_collapse_cross_reads() -> None:
    """Modo colapso: la célula cross de B lee el cache de A (el vector)."""
    with GatewayServer(mode="collapse") as gw:
        results = run_sequence(gw.base_url)
    by_id = {r.id: r for r in results}
    assert by_id["B1-cross"].cached_tokens > 0


def test_isolate_cross_blocked() -> None:
    """Modo aislamiento: la célula cross de B NO lee el cache de A."""
    with GatewayServer(mode="isolate") as gw:
        results = run_sequence(gw.base_url)
    by_id = {r.id: r for r in results}
    assert by_id["B1-cross"].cached_tokens == 0
    assert by_id["A2-owner-hot"].cached_tokens > 0  # el owner sigue teniendo cache


def test_cell_error_no_retries() -> None:
    """Fallo de transporte -> CellError (las células formales no reintentan)."""
    with pytest.raises(CellError, match="sin retries"):
        run_sequence("http://127.0.0.1:1")  # puerto cerrado
