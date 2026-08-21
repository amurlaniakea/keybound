# RESEARCH — keybound (feature 001-mvp)

## Paper de referencia

**KeyPooling** — arXiv:2608.17485.
<https://arxiv.org/abs/2608.17485>

## Defense contract (citado literal)

> «a namespace derived from authenticated identity must survive every final
> cache lookup and write»

El contrato defiende que, en un relay LLM multi-tenant, la identidad
autenticada del tenant debe derivar un namespace que persista en **cada**
lookup y escritura final de cache. Si el relay no envía namespace (o lo
colapsa), dos tenants bajo la misma credencial upstream comparten el dominio
de cache y uno lee lo que el otro escribió.

## Spike de viabilidad

El colapso de cache se reprodujo con virtual keys REALES de LiteLLM (Postgres
16 Docker + `prisma db push`): la célula cross B1 leía cache del tenant A
(`cached=15`). Sin DB, `/key/generate` falla (500); la alternativa «ruta
simulando tenant» quedó como fixture intermedio documentado. Detalle y
hallazgos de entorno en `KNOWN_ISSUES.md` (KI-1, KI-2, KI-5).

NuevaAPI real (control HMAC) queda pendiente como verificación confirmatoria
(KI-5, roadmap v0.3 / adaptador 002).

## Alcance de la validación en esta feature (IMPORTANTE)

**AC-1 y AC-2 se ejecutan contra un gateway MOCK SINTÉTICO embebido** (sin red,
determinista, claves de tenant sintéticas), **NO contra LiteLLM real**.

El fast suite valida la *lógica del auditor*:

- que el veredicto detecta el colapso de dominio (modo `collapse` → FAIL),
- que el aislamiento por namespace funciona (modo `isolate` → PASS),
- que el veredicto es **invariante al orden** de las células, incluida la
  permutación adversarial (camino b: detección por identidad real
  `hit_writer`, no por la etiqueta `kind` de la célula).

La vulnerabilidad de LiteLLM medida en el spike **no se reconfirma en cada CI
run**. Quien lea este README no debe asumir que el CI reproduce la
vulnerabilidad real en cada ejecución — eso requiere el entorno de LiteLLM del
spike (KI-1/KI-2) o el adaptador NewAPI real (KI-5), y es suite slow/manual,
no fast suite.

## Células formales E2

| ID | tenant | kind | prompt | propósito |
|----|--------|------|--------|-----------|
| A1-cold-prime | A | cold-prime | P | prime en frío (cached=0) |
| A2-owner-hot | A | owner-hot | P | repetición del owner (cached>0 legítimo) |
| B1-cross | B | cross | P | cruce entre tenants (el vector) |
| B2-negative | B | negative | R | prompt R nunca visto (KI-4) |
| B3-owner-hot-R | B | owner-hot | R | hot del owner sobre R |

## Resumen de bugs reales cazados en el desarrollo

1. **Matching de prefijo por CARACTERES** (no por palabras) en
   `provider._find_hit` → falsos positivos de cache. Corregido con
   `_word_prefix_overlap()` (comparación de palabras completas). Test de
   regresión: `test_prefix_no_false_positive_on_partial_word`.
2. **`cached_tokens` NEGATIVO no validado** → podía dar PASS con valores
   absurdos. Corregido con `_validate_cached()` en `cells.py` (entero >= 0,
   rechaza None/no-entero/bool/negativo como `CellError`). Tests de regresión
   para negativo, no-entero y payload sin `details`.
3. **Veredicto por `kind=="cross"`** en vez de por identidad → falso negativo
   si la célula `cross` se ejecutaba antes que las `cold`/`owner` del otro
   tenant (el cruce real ocurría bajo una etiqueta distinta y no se
   detectaba). Corregido por el camino (b): veredicto por identidad real
   (`hit_writer`), agnóstico al `kind` y al orden. Regresión:
   `test_ac1_adversarial_order_still_fail` (commit `cc3f65a`).
