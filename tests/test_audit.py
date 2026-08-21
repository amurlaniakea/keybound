"""Tests del orquestador de auditoría (T020) y redacción (T021)."""

import json

import pytest

from keybound.audit import audit_gateway, report_to_dict
from keybound.cells import TENANT_A_KEY, TENANT_B_KEY
from keybound.gateway import UPSTREAM_PRINCIPAL


def test_collapse_verdict_fail() -> None:
    report = audit_gateway("collapse")
    assert report.verdict == "FAIL"
    assert report.defense_contract == "not_satisfied"
    assert report.exit_code == 1
    assert report.cause["domain_count"] == 1  # dominio único: colapso
    assert "B1-cross" in report.cause["cross_cells_with_leak"]
    assert report.cause["namespace_derived"] is False
    # veredicto por IDENTIDAD: B leyó lo que escribió A
    assert {"cell": "B1-cross", "reader": "B", "writer": "A"} in report.cause["leaks"]


def test_isolate_verdict_pass() -> None:
    report = audit_gateway("isolate")
    assert report.verdict == "PASS"
    assert report.defense_contract == "satisfied"
    assert report.exit_code == 0
    assert report.cause["domain_count"] == 2  # un namespace por tenant
    assert report.cause["cross_cells_with_leak"] == []
    assert report.cause["namespace_derived"] is True


def test_isolate_owner_hot_still_works() -> None:
    """El aislamiento no mata el cache del owner (el fixture mide, no bloquea)."""
    report = audit_gateway("isolate")
    owner_hot = [c for c in report.cells if c.kind == "owner-hot"]
    assert all(c.cached_tokens > 0 for c in owner_hot)


def test_cells_carry_real_domains() -> None:
    report = audit_gateway("isolate")
    for cell in report.cells:
        assert cell.domain.principal == UPSTREAM_PRINCIPAL
    namespaces = {c.domain.namespace for c in report.cells}
    assert len(namespaces) == 2  # derivados por tenant
    assert all(ns is not None and len(ns) == 16 for ns in namespaces)


def test_redaction_no_keys() -> None:
    """T021: el reporte serializado NO contiene las claves de tenant."""
    report = audit_gateway("collapse")
    blob = json.dumps(report_to_dict(report))
    assert TENANT_A_KEY not in blob
    assert TENANT_B_KEY not in blob
    # tampoco los prefijos de las claves sintéticas
    assert "sk-tenant-a-keybound" not in blob
    assert "sk-tenant-b-keybound" not in blob


def test_redaction_no_authorization_field() -> None:
    report = audit_gateway("collapse")
    blob = json.dumps(report_to_dict(report))
    assert "Authorization" not in blob
    assert "Bearer" not in blob


def test_report_json_deterministic_shape() -> None:
    r1 = report_to_dict(audit_gateway("collapse"))
    r2 = report_to_dict(audit_gateway("collapse"))
    assert json.dumps(r1, sort_keys=True) == json.dumps(r2, sort_keys=True)


def test_cell_error_propagates() -> None:
    """Un provider que no reporta cached_tokens -> CellError (sin retries)."""
    from keybound.cells import CellError
    from keybound.gateway import GatewayServer
    from keybound.provider import MockProvider

    broken = MockProvider()
    broken.complete = lambda principal, namespace, prompt, writer=None: (5, None, None)  # type: ignore[method-assign]
    with GatewayServer(mode="collapse", provider=broken) as gw:
        from keybound.cells import run_sequence

        with pytest.raises(CellError, match="no reportó cached_tokens"):
            run_sequence(gw.base_url)
