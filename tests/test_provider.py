"""Tests unitarios del MockProvider (T010)."""


from keybound.provider import MockProvider, approx_tokens


def test_approx_tokens_words() -> None:
    assert approx_tokens("hola mundo") == 2
    assert approx_tokens("   ") == 1  # mínimo 1


def test_cold_prime_returns_zero() -> None:
    p = MockProvider()
    n, cached = p.complete("principal", None, "the quick brown fox")
    assert n == 4
    assert cached == 0


def test_owner_hot_repeat_full() -> None:
    p = MockProvider()
    p.complete("principal", None, "the quick brown fox")
    n, cached = p.complete("principal", None, "the quick brown fox")
    assert cached == n  # repeat exacto en el mismo dominio


def test_namespace_separates_domains() -> None:
    p = MockProvider()
    p.complete("principal", "ns-a", "the quick brown fox")
    n, cached = p.complete("principal", "ns-b", "the quick brown fox")
    assert cached == 0  # dominio distinto (namespace distinto)


def test_principal_separates_domains() -> None:
    p = MockProvider()
    p.complete("principal-a", None, "the quick brown fox")
    _, cached = p.complete("principal-b", None, "the quick brown fox")
    assert cached == 0


def test_prefix_share_partial() -> None:
    p = MockProvider()
    p.complete("principal", None, "the quick brown")
    n, cached = p.complete("principal", None, "the quick brown fox jumps")
    assert n == 5
    assert cached == 3  # tokens del prefijo compartido


def test_prefix_no_false_positive_on_partial_word() -> None:
    """Regresión (auditoría 2026-08-20): el matching es por PALABRAS, no
    caracteres. 'the quick brown' NO es prefijo de 'the quick brownie fox'
    (brown != brownie) -> cached debe ser 0, no 3."""
    p = MockProvider()
    p.complete("principal", None, "the quick brown")
    n, cached = p.complete("principal", None, "the quick brownie fox")
    assert n == 4
    assert cached == 0


def test_observations_recorded() -> None:
    p = MockProvider()
    p.complete("principal", None, "x")
    p.complete("principal", "ns", "y")
    assert [(o.principal, o.namespace) for o in p.observations] == [
        ("principal", None),
        ("principal", "ns"),
    ]


def test_reset_clears_state() -> None:
    p = MockProvider()
    p.complete("principal", None, "the quick brown fox")
    p.reset()
    _, cached = p.complete("principal", None, "the quick brown fox")
    assert cached == 0
