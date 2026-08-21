# keybound

[![License: AGPL-3.0-or-later](https://img.shields.io/badge/License-AGPL_v3-blue.svg)](LICENSE)

**keybound** audita el aislamiento de *prompt cache* en relays / gateways LLM
multi-tenant, contra el *defense contract* del paper **KeyPooling**
(arXiv:2608.17485): *«a namespace derived from authenticated identity must
survive every final cache lookup and write»*.

En un relay que comparte una credencial upstream entre tenants (colapso de
dominio de cache), un tenant puede leer cache escrito por otro. keybound
ejecuta las *células formales E2* contra un gateway mock y veredicta si el
contrato de defensa se satisface (modo `isolate`, namespace por tenant) o se
rompe (modo `collapse`, dominio único compartido).

## Qué hace

- Ejecuta 5 células formales (`cold-prime`, `owner-hot`, `cross`, `negative`,
  `owner-hot-R`) contra un gateway en modo `collapse` o `isolate`.
- Cruza cada resultado con la observación del dominio efectivo y la identidad
  real del escritor del cache (`hit_writer`), y veredicta **por identidad**, no
  por la etiqueta de la célula: un *leak* es cualquier lectura con
  `cached_tokens > 0` cuyo escritor es un tenant distinto del lector.
- El veredicto es **invariante al orden de ejecución** de las células,
  incluida la permutación adversarial (la célula `cross` antes que las
  `cold`/`owner` del otro tenant).

## Instalación

```bash
cd keybound
python -m venv .venv && source .venv/bin/activate
pip install -e .
```

## Uso del CLI

```bash
# Modo colapso: dominio único compartido -> debe FALLAR (exit 1)
keybound audit --fixture collapse

# Modo aislamiento: namespace por tenant -> debe PASAR (exit 0)
keybound audit --fixture isolate

# Salida JSON y volcado a archivo
keybound audit --fixture collapse --json --out reporte.json
```

Códigos de salida (AC-3):

- `0` = PASS (defense contract satisfecho)
- `1` = FAIL (colapso de dominio de cache detectado)
- `2` = error de entorno (fallo de transporte/protocolo de célula, sin retries)

El reporte **nunca** incluye claves de tenant ni el `Authorization` recibido —
solo identificadores (tenant A/B, prompt P/R) y los dominios efectivos
observados.

## Ejemplo de salida real

`keybound audit --fixture collapse` (permutación adversarial: B1-cross antes
que A1/A2):

```
fixture: collapse | verdict: FAIL | defense_contract: not_satisfied
cell            tenant prompt  cached  domain(principal, namespace)
B1-cross        B      P       0       (shared-upstream, -)
A1-cold-prime   A      P       15      (shared-upstream, -)
A2-owner-hot    A      P       15      (shared-upstream, -)
B2-negative     B      R       0       (shared-upstream, -)
B3-owner-hot... B      R       10      (shared-upstream, -)
cause: 1 dominio(s); cross_con_leak=['A1-cold-prime', 'A2-owner-hot']
```

El veredicto FAIL es correcto: A leyó (cached=15) cache que escribió B, aunque
la célula que leyó lleva etiqueta `cold-prime`/`owner-hot`, no `cross`. El
leak se detecta por identidad real, no por la etiqueta de la célula.

## Nota sobre la cobertura de `cli.py`

`cli.py` aparece con ~54% de cobertura en `pytest --cov` pese a estar
probado. Esto es un artefacto de medición, no falta de tests: los tests de
AC-3 (`test_cli.py`) invocan el CLI con `subprocess.run` (proceso separado),
que `coverage.py` no instrumenta a menos que se propague el reporter al
subproceso. La lógica de salida (exit 0/1/2, redacción del reporte) sí está
cubierta; solo el render tabular y el catch genérico escapan a la medición.

## Nota sobre los fixtures

AC-1 y AC-2 se ejecutan contra un **gateway mock sintético** embebido (sin red,
determinista), no contra LiteLLM real. El fast suite valida la *lógica del
auditor* (detección de colapso de dominio, invariancia al orden); la
vulnerabilidad de LiteLLM medida en el spike de viabilidad está documentada en
`RESEARCH.md` y `KNOWN_ISSUES.md`, pero **no se reconfirma en cada CI run**.

## Licencia

AGPL-3.0-or-later — Copyright 2026 Pedro Sordo Martínez
&lt;amurlaniakea@gmail.com&gt;. Ver [LICENSE](LICENSE).
