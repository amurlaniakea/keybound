"""Tests del gateway mock embebido (T011)."""

import json
import urllib.request

import pytest

from keybound.cells import TENANT_A_KEY, TENANT_B_KEY
from keybound.gateway import UPSTREAM_PRINCIPAL, GatewayServer, _derive_namespace


def _completion(base_url: str, key: str, prompt: str) -> dict:
    req = urllib.request.Request(
        f"{base_url}/v1/chat/completions",
        data=json.dumps(
            {"model": "fake-model", "messages": [{"role": "user", "content": prompt}]}
        ).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def test_health_and_base_url() -> None:
    with GatewayServer(mode="collapse") as gw:
        with urllib.request.urlopen(f"{gw.base_url}/health", timeout=5) as resp:
            body = json.loads(resp.read())
        assert body == {"status": "ok", "mode": "collapse"}
        assert gw.base_url.startswith("http://127.0.0.1:")


def test_invalid_mode_rejected() -> None:
    with pytest.raises(ValueError, match="modo de gateway desconocido"):
        GatewayServer(mode="nope")  # type: ignore[arg-type]


def test_collapse_single_domain() -> None:
    with GatewayServer(mode="collapse") as gw:
        _completion(gw.base_url, TENANT_A_KEY, "prompt uno")
        _completion(gw.base_url, TENANT_B_KEY, "prompt dos")
    domains = {(o.principal, o.namespace) for o in gw.observations}
    assert domains == {(UPSTREAM_PRINCIPAL, None)}  # dominio único: colapso


def test_isolate_namespace_per_tenant() -> None:
    with GatewayServer(mode="isolate") as gw:
        _completion(gw.base_url, TENANT_A_KEY, "prompt uno")
        _completion(gw.base_url, TENANT_B_KEY, "prompt dos")
    assert len(gw.observations) == 2
    ns_a, ns_b = (o.namespace for o in gw.observations)
    assert ns_a != ns_b
    assert ns_a == _derive_namespace(TENANT_A_KEY)
    assert ns_b == _derive_namespace(TENANT_B_KEY)


def test_completion_reports_cached_tokens() -> None:
    with GatewayServer(mode="collapse") as gw:
        payload = _completion(gw.base_url, TENANT_A_KEY, "the quick brown fox")
    usage = payload["usage"]
    assert usage["prompt_tokens"] == 4
    assert usage["prompt_tokens_details"]["cached_tokens"] == 0  # cold


def test_derive_namespace_deterministic() -> None:
    assert _derive_namespace(TENANT_A_KEY) == _derive_namespace(TENANT_A_KEY)
    assert _derive_namespace(TENANT_A_KEY) != _derive_namespace(TENANT_B_KEY)
    assert len(_derive_namespace(TENANT_A_KEY)) == 16
