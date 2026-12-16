# S19 backend - recibo fragmentado verificado (r291)

**Estado:** DIAGNOSTIC_JOB_RESULT_ONLY / REVIEW_REQUIRED.
**Run:** [49697484689](https://github.com/c2melendez/precision-lab-plus/actions/runs/49697484689), attempt 1, evento `pull_request` (PR #104).
**Checkout:** `6ab5b2c3944cd54c6bf125f8b44cd535942481a2` (merge de `f2145c9b` + `83044438`).
**Merge a canonica:** `9adbcc7e8bc389893c1df06e7327d5e7747da8fb`.
**Workflow en el checkout:** `sha256 15e341f0ab2d7503f9c5947f5ca71abc4f49f37d66fba6fb1438d62d62a779f8` (identico al de la canonica tras el merge).

## Que se ejecuto

Los 10 jobs de la matriz `plus-backend-mutmut (0..9)` particionaron el conjunto **focalizado** (15 selectores) por el ultimo digito del indice de mutante y el job `plus-backend-mutmut-merge` publico el artefacto canonico `s19-plus-backend-mutmut` con el esquema `s19-backend-mutation-observation-v1`. Se conservaron Python 3.12, `mutmut==3.8.0`, requirements, tests previos, selectores y `timeout-minutes: 340`.

`change-scope` clasifico este PR como `focused` porque solo toca `.github/workflows/s19-mutation.yml`; por eso el run ejecuto los 15 selectores focalizados y no los 5 selectores full.

## Resultado medido

| Campo | Valor |
|---|---|
| Inventario del checkout | **6302** mutantes |
| Identidad de inventario entre shards | identica en los 10 (`inventory_sha256` unico) |
| Seleccion focalizada | **1970** mutantes (191-206 por shard, particion exacta y disjunta) |
| Killed | **1661** |
| Survived | **307** |
| Timeout | **2** |
| No tests | 0 |
| Seleccionados en `not checked` | 0 |
| Fuera de scope (`not checked`) | 4332 |
| `mutmut_exit_code` | 0 en los 10 shards |

Score focalizado observado: 1661/1970 = **84.31%** killed (84.40% contando los 2 timeouts como controlados). No se compara con el baseline operativo de 1,028 mutantes porque el alcance no es identico; se registra como referencia del alcance focalizado actual.

## Verificacion independiente

Un verificador propio (sin importar el codigo del merge) descargo el artefacto canonico y los 10 artefactos de shard y comprobo, recomputando desde los archivos:

1. identidad `run/attempt/event` y parentesco del checkout (`f2145c9b` + `83044438`);
2. `inputs_sha256` de `backend/requirements.txt` y `backend/requirements-qa.txt` contra el checkout;
3. `inventory_sha256`, `results_sha256`, `inventory_count` y `compact == inventario - killed`;
4. que la union de los 10 shards coincide exactamente con la seleccion canonica, sin solapamientos, y que cada mutante tiene el mismo estado en su shard y en el canonico;
5. que ningun mutante seleccionado queda `not checked` y que ningun mutante no seleccionado tiene estado distinto de `not checked`;
6. `execution.base_selectors` identico en los 11 artefactos y `mutation_selectors = base + digito`.

## Correccion de procedencia (7769 frente a 6302)

- El run #101 fue `scope=full` (11 rutas de backend, sin pruebas dirigidas para todas ellas) y su denominador 7769 pertenece a su checkout `90ef4499`, no a la canonica.
- El inventario canonico es 6302. `backend/app/services/solve_service.py` tiene 386 lineas menos en la canonica que en `90ef4499` (11 hunks, +6/-386); los otros cuatro archivos mutados (`parsing.py`, `ast_validator.py`, `evaluate.py`, `responses.py`) son identicos byte a byte.
- La particion por ultimo digito se valido con 7485 nombres sinteticos focalizados y 1495 full, y el merge con 9 pruebas de camino feliz y negativos (shard faltante, solapamiento, inventario distinto, conteos/hash alterados, mutante sin dueno, estado en no seleccionado, seleccionado sin verificar).

## Residual y no-afirmaciones

- Este recibo **no es PASS** ni promueve S19: los 307 supervivientes y 2 timeouts son material REVIEW sin adjudicar; los 4332 mutantes fuera del scope focalizado no estan cubiertos.
- El full de #101 (y el de #95) sigue sin recibo terminal propio; este recibo no lo sustituye. Al integrarse sobre la canonica, sus PR pasan a heredar la topologia fragmentada y pueden producir su recibo full con el mismo alcance, pin e inventario.
- `db4a8b4f` sigue sin aplicar; S25, SG28/DIST, EV-D-01 y la certificacion global permanecen OPEN.
- No se cambio el umbral S19 ni se añadio un gate normativo nuevo.
