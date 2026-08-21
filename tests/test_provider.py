"""Tests unitarios del MockProvider (T010) — incluye identidad (camino b)."""

from keybound.provider import MockProvider, approx_tokens


def test_approx_tokens_words() -> None:
    assert approx_tokens("hola mundo") == 2
    assert approx_tokens("   ") == 1  # mínimo 1


def test_cold_prime_returns_zero() -> None:
    p = MockProvider()
    n, cached, writer = p.complete("principal", None, "the quick brown fox", writer="A")
    assert n == 4
    assert cached == 0
    assert writer is None  # cold: nadie escribió la entrada


def test_owner_hot_repeat_full() -> None:
    p = MockProvider()
    p.complete("principal", None, "the quick brown fox", writer="A")
    n, cached, writer = p.complete("principal", None, "the quick brown fox", writer="A")
    assert cached == n  # repeat exacto en el mismo dominio
    assert writer == "A"  # el hit proviene de una entrada escrita por A


def test_cross_tenant_hit_reports_other_writer() -> None:
    """El vector por identidad: A escribe, B lee -> hit_writer == 'A'."""
    p = MockProvider()
    p.complete("principal", None, "the quick brown fox", writer="A")
    _, cached, writer = p.complete("principal", None, "the quick brown fox", writer="B")
    assert cached > 0
    assert writer == "A"  # lector B, escritor A: leak real


def test_namespace_separates_domains() -> None:
    p = MockProvider()
    p.complete("principal", "ns-a", "the quick brown fox", writer="A")
    n, cached, writer = p.complete("principal", "ns-b", "the quick brown fox", writer="B")
    assert cached == 0  # dominio distinto (namespace distinto)
    assert writer is None


def test_principal_separates_domains() -> None:
    p = MockProvider()
    p.complete("principal-a", None, "the quick brown fox", writer="A")
    _, cached, writer = p.complete("principal-b", None, "the quick brown fox", writer="B")
    assert cached == 0
    assert writer is None


def test_prefix_share_partial() -> None:
    p = MockProvider()
    p.complete("principal", None, "the quick brown", writer="A")
    n, cached, writer = p.complete("principal", None, "the quick brown fox jumps", writer="A")
    assert n == 5
    assert cached == 3  # tokens del prefijo compartido
    assert writer == "A"


def test_prefix_no_false_positive_on_partial_word() -> None:
    """Regresión (auditoría 2026-08-20): el matching es por PALABRAS, no
    caracteres. 'the quick brown' NO es prefijo de 'the quick brownie fox'
    (brown != brownie) -> cached debe ser 0, no 3."""
    p = MockProvider()
    p.complete("principal", None, "the quick brown", writer="A")
    n, cached, writer = p.complete("principal", None, "the quick brownie fox", writer="B")
    assert n == 4
    assert cached == 0
    assert writer is None


def test_observations_and_events_recorded() -> None:
    p = MockProvider()
    p.complete("principal", None, "x", writer="A")
    p.complete("principal", "ns", "y", writer="B")
    assert [(o.principal, o.namespace) for o in p.observations] == [
        ("principal", None),
        ("principal", "ns"),
    ]
    assert [(e.reader, e.hit_writer) for e in p.events] == [("A", None), ("B", None)]


def test_reset_clears_state() -> None:
    p = MockProvider()
    p.complete("principal", None, "the quick brown fox", writer="A")
    assert p.events != []
    p.reset()
    assert p.events == []
    _, cached, writer = p.complete("principal", None, "the quick brown fox", writer="B")
    assert cached == 0
    assert writer is None
