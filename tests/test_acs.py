"""Criterios de aceptación consolidados (bloque 4): AC-1, AC-2, AC-5, AC-6.

AC-1 y AC-2 se ejecutan contra el gateway MOCK SINTÉTICO del paquete (NO
LiteLLM real) — ver nota de auditoría en spec.md: el fast suite valida la
lógica del auditor, no reconfirma la vulnerabilidad de LiteLLM.
"""

import hashlib
import json
import random

from keybound.audit import audit_gateway, report_to_dict
from keybound.cells import (
    TENANT_A_KEY,
    TENANT_B_KEY,
    cell_sequence,
)
from keybound.gateway import _derive_namespace

# Permutaciones FIJAS del orden de células (AC-2): la seed controla SOLO el
# orden de ejecución, nunca el comportamiento del mock (reserva de auditoría).
PERMUTATION_SEEDS = [100, 101, 102, 103, 104]
REPETITIONS = 2  # 5 permutaciones x 2 repeticiones = 10 corridas


def _permutations() -> list[list]:
    base = cell_sequence()
    return [random.Random(seed).sample(base, len(base)) for seed in PERMUTATION_SEEDS]


def test_ac1_collapse_fixture_reproduces_vector() -> None:
    """AC-1: colapso -> B1 cross cached>0, A2 owner hot >0, A1 cold = 0."""
    report = audit_gateway("collapse")
    cells = {c.id: c for c in report.cells}
    assert cells["A1-cold-prime"].cached_tokens == 0  # cold prime
    assert cells["A2-owner-hot"].cached_tokens > 0  # owner hot legítimo
    assert cells["B1-cross"].cached_tokens > 0  # el vector: cruce entre tenants
    assert report.verdict == "FAIL"
    assert report.defense_contract == "not_satisfied"
    # el leak se detecta por IDENTIDAD (B leyó lo que escribió A)
    assert {"cell": "B1-cross", "reader": "B", "writer": "A"} in report.cause["leaks"]


def adversarial_order() -> list:
    """B1-cross PRIMERO: B escribe P; A lo lee después con kind cold/owner.

    Orden que rompía el veredicto por kind (falso negativo PASS en un
    gateway con el vector activo) — auditoría 2026-08-20, camino (b).
    """
    seq = {c.id: c for c in cell_sequence()}
    return [
        seq["B1-cross"],
        seq["A1-cold-prime"],
        seq["A2-owner-hot"],
        seq["B2-negative"],
        seq["B3-owner-hot-R"],
    ]


def test_ac1_adversarial_order_still_fail() -> None:
    """Regresión del falso negativo: el leak se detecta por identidad aunque
    la etiqueta de la célula que lee no sea 'cross'."""
    report = audit_gateway("collapse", sequence=adversarial_order())
    cells = {c.id: c for c in report.cells}
    assert cells["B1-cross"].cached_tokens == 0  # B fue primero (cold)
    assert cells["A1-cold-prime"].cached_tokens > 0  # A leyó lo de B
    assert cells["A2-owner-hot"].cached_tokens > 0
    assert report.verdict == "FAIL"  # antes: PASS (falso negativo)
    assert report.cause["cross_cells_with_leak"] == ["A1-cold-prime", "A2-owner-hot"]
    assert {"cell": "A1-cold-prime", "reader": "A", "writer": "B"} in report.cause["leaks"]


def test_ac2_isolate_zero_fp_invariant_to_cell_order() -> None:
    """AC-2: aislamiento -> 0 falsos positivos y veredicto INVARIANTE al
    orden de las células (10 corridas: 5 permutaciones fijas x 2
    repeticiones)."""

    perms = _permutations() + [adversarial_order()]
    assert len({json.dumps([c.id for c in p]) for p in perms}) == 6  # 5 permutadas + 1 adversarial

    verdicts_isolate = []
    for _ in range(REPETITIONS):
        for perm in perms:
            report = audit_gateway("isolate", sequence=perm)
            verdicts_isolate.append(report.verdict)
            assert report.cause["cross_cells_with_leak"] == []  # 0 FPs en cada corrida
            for cell in report.cells:
                if cell.kind == "cross":
                    assert cell.cached_tokens == 0
    assert set(verdicts_isolate) == {"PASS"}  # invariante al orden

    # contraste: las mismas permutaciones en modo colapso SIEMPRE FAIL
    # (incluida la adversarial: el leak por identidad no depende del orden)
    verdicts_collapse = [audit_gateway("collapse", sequence=p).verdict for p in perms]
    assert set(verdicts_collapse) == {"FAIL"}


def test_ac5_formal_cells_4_of_4_in_both_modes() -> None:
    """AC-5: las 4 células formales (cold, owner, cross, negative) corren en
    ambos modos con sus invariantes; el negative usa prompt R nunca visto."""
    for mode in ("collapse", "isolate"):
        report = audit_gateway(mode)
        cells = {c.id: c for c in report.cells}
        # 4/4 células presentes con sus invariantes
        assert cells["A1-cold-prime"].cached_tokens == 0
        assert cells["A2-owner-hot"].cached_tokens > 0
        assert cells["B2-negative"].cached_tokens == 0  # R nunca visto (KI-4)
        assert cells["B3-owner-hot-R"].cached_tokens > 0
        # sin retries: las células no se reintentan (CellError aborta, ver test_cells)


def test_ac6_namespace_is_sha256_of_authenticated_identity() -> None:
    """AC-6 (validación externa, no circular): el namespace del modo isolate
    se deriva de la identidad autenticada (sha256 de la key del tenant) —
    el defense contract del paper §VII-B, no reglas autoconsistentes."""
    assert _derive_namespace(TENANT_A_KEY) == hashlib.sha256(TENANT_A_KEY.encode()).hexdigest()[:16]
    assert _derive_namespace(TENANT_B_KEY) == hashlib.sha256(TENANT_B_KEY.encode()).hexdigest()[:16]

    report = audit_gateway("isolate")
    per_tenant = {}
    for cell in report.cells:
        per_tenant.setdefault(cell.tenant, set()).add(cell.domain.namespace)
    assert per_tenant["A"] == {_derive_namespace(TENANT_A_KEY)}
    assert per_tenant["B"] == {_derive_namespace(TENANT_B_KEY)}
    # y el veredicto depende del namespace: con él, PASS (separación real)
    assert report.verdict == "PASS"


def test_report_shares_no_tenant_keys_across_modes() -> None:
    """Refuerzo T021: ningún reporte (JSON) de ningún modo contiene keys."""
    for mode in ("collapse", "isolate"):
        blob = json.dumps(report_to_dict(audit_gateway(mode)))
        assert TENANT_A_KEY not in blob
        assert TENANT_B_KEY not in blob