# Política operativa vigente v2.0


> **Autoridad rectora vigente:** STEM v2.2 y SCI v2.2 son definitivos por decisión expresa del propietario. Esta documentación local está subordinada a [STEM v2.2](https://github.com/c2melendez/Academia_Play/blob/main/sistema-maestro/stem/v2.2/PROMPT_MAESTRO.md) y [SCI v2.2](https://github.com/c2melendez/Academia_Play/blob/main/sistema-maestro/stem/v2.2/PROMPT_SCI.md); las antiguas menciones de candidatura/activación no suspenden su vigencia. La migración de lectores, esquemas e instrumentos debe probarse sin modificar criterios científicos, tolerancias, oráculos, seguridad ni gates.
>
> Antes de ejecutar, reconciliar la rama canónica bilateral, HEAD, árbol y `continuity.json` de ambos miembros. Si `reconciled_head_sha` no coincide con HEAD, marcar el estado para reconciliación y no heredar `next_action` hasta resolverlo. No modificar el índice para simular sincronía ni crear continuidad paralela.


Leer [SYSTEM_V2.md](SYSTEM_V2.md) y EXECUTION_PROTOCOL.md antes de continuar. La política P0–P3 de familias, lotes adaptativos y cola elegible prevalece sobre cuotas de 80 y selección serial históricas. Conservar contratos, gates y bloqueos. El piloto `certification-batch-v2` genera observaciones por ID, no certificación automática. Verificar corridas y evidencias antes de aceptar; mantener el runner histórico para gates.

# Precision Lab — Certification System

Este directorio es la fuente canónica de continuidad del sistema de certificación.

## Regla de autoridad
Las instrucciones operativas, el estado actual, el historial de ejecución, las excepciones y el siguiente paso viven versionados en el repositorio. Un prompt externo no debe duplicar ni sustituir esta información.

## Prompt único
El bootstrap estable para cualquier nueva sesión es:
- `qa/certification/CONTINUATION_PROMPT.md`

El estado variable del proyecto no debe copiarse dentro del prompt.

## Orden de lectura obligatorio
1. `qa/certification/README.md`
2. `qa/certification/CURRENT_STATE.md`
3. `qa/certification/EXECUTION_PROTOCOL.md`
4. `qa/certification/MANUAL_CAPABILITY_GAPS.md`
5. `qa/certification/EXECUTION_LOG.md`
6. El spec/test indicado en CURRENT_STATE.
7. Los logs de GitHub Actions de la última corrida indicada.

## Repositorios coordinados
- Lite: c2melendez/precision-lab-lite
- Plus: c2melendez/precision-lab-plus
- Rama activa: `qa/syntax-audit-in625-a1`

## Principio de continuidad
No reconstruir el contexto desde chat, ZIPs ni handoffs históricos. Verificar HEAD/runs reales y continuar desde el “Siguiente paso exacto” de CURRENT_STATE.

## Regla de sincronización
Toda modificación sustantiva debe reflejarse en ambos repositorios durante la misma operación lógica.

## Tablero global
Consultar [GLOBAL_CERTIFICATION_DASHBOARD.md](GLOBAL_CERTIFICATION_DASHBOARD.md) para alcance por módulo, evidencia, bloqueos y pendientes. Actualizarlo con los cierres bilaterales; sus conteos de tests no son porcentajes de requisitos certificados.


## Hoja de ruta obligatoria
Leer [ROADMAP_CONTINUITY.md](ROADMAP_CONTINUITY.md) en cada sesión junto con continuity.json y CONTINUITY.md. La hoja coordina P1–P5 y RUN/WAIT/REUSE/DIAGNOSE/REVIEW; no reemplaza contratos ni cambia criterios de aceptación. El siguiente objetivo válido sigue siendo el de continuity.json.

## Continuidad entre sesiones
Tras resolver la rama canónica, leer [continuity.json](continuity.json) y [CONTINUITY.md](CONTINUITY.md) antes de lanzar Actions. CURRENT_STATE y el tablero muestran solo el corte vigente; la historia anterior está archivada con enlaces en EXECUTION_LOG. No confundir un run REUSE con una ejecución de tests nueva.


## Si README de la rama predeterminada no contiene el puntero canónico
1. Consultar metadatos del repositorio y del run de Actions aportado por el usuario: obtener default_branch y head_branch reales, sin asumir que main es la rama de certificación.
2. Leer qa/certification/continuity.json en la rama candidata del run y en el producto pareado. Exigir que canonical_branch coincida con la candidata en ambos y verificar HEAD, runs recientes, protocolo y siguiente tarea. Los IDs antiguos solo permiten descubrir la rama; no acreditan el estado actual.
3. Si no hay run de referencia, enumerar ramas y buscar el índice y README de certificación. Elegir solo con evidencia bilateral consistente y vigente. Si hay varios candidatos incompatibles, continuar la inspección y aclarar la ambigüedad antes de publicar; no escoger por memoria del chat o número de revisión aislado.
4. No reiniciar desde el estado S26 histórico de main ni repetir pruebas por ausencia del puntero. No cambiar default_branch, mover referencias ni lanzar CI para descubrir dónde estamos.
5. El puntero en README predeterminado puede corregirse mediante un cambio documental acotado; mientras falte, la recuperación por Actions + índices bilaterales verificados mantiene la continuidad. Esta regla es genérica, no un snapshot de un caso o SHA.


## Workflow principal de certificación

El método primario para ejecutar gates es `.github/workflows/certification-runner.yml` del repositorio correspondiente. Lee sus inputs y el estado canónico antes de cualquier despacho. La documentación de continuidad y la evidencia de Actions determinan si corresponde RUN, WAIT, REUSE, DIAGNOSE o REVIEW.

## Fallback condicionado: Precision Lab Bridge / Cert Runner Compass

- [Procedimiento de fallback](EXCEPTION_PARALLEL_CERTIFICATION_WITH_COMPASS_BRIDGE.md): usar únicamente si el LLM no puede acceder, leer o utilizar `.github/workflows/certification-runner.yml` en el/los repositorios necesarios. En ese caso, debe informar la limitación y solicitar autorización/instrucciones al responsable antes de utilizar Bridge/Compass.
- Compass no es el método predeterminado, no reemplaza el workflow y no modifica criterios de certificación.


## Cert Runner Compass — suite de idempotencia

Estado vigente: [BRIDGE_CERT_COMPASS_V1_1_STATUS_2026-10-28.md](BRIDGE_CERT_COMPASS_V1_1_STATUS_2026-10-28.md). El informe de sesión anterior es histórico. No ejecutar POST/dispatch sin autorización explícita; esta suite sigue NO CERTIFICADA hasta cerrar sus pendientes documentados.

## Corte STEM-CORTE-20261214-01 — decisión del propietario 2026-12-14
Leer [mandato SCI v2.2](PROMPT_SCI_v2.2.md), mandato rector definitivo [SCI v2.2](https://github.com/c2melendez/Academia_Play/blob/main/sistema-maestro/stem/v2.2/PROMPT_SCI.md) y [STEM v2.2](https://github.com/c2melendez/Academia_Play/blob/main/sistema-maestro/stem/v2.2/PROMPT_MAESTRO.md), y [corte local](CORTE_STEM_2026-12-14.md). Las decisiones de despliegue y vigencia son vinculantes en su materia; perfiles completos y enums requieren migración §10. El pin histórico PROMPT_SCI.md v2.1 y contratos nativos se preservan mientras lectores no se adapten.

**Render SCI:** únicamente servicios/repositorios temporales de certificación ya autorizados (no son producción final), solo cuando se cumpla una etapa de certificación que requiera publicación o sea estrictamente necesario para una obligación sin evidencia CI/local/recibo compatible. No auto-deploy por commit, PR, documentación o cierre STEM; verificar cuenta/workspace/servicio/repo/rama/SHA, cuota, alternativa y necesidad, recuperar despliegue idéntico y registrar deploy ID y smoke. Si proveedor no verificable, REVIEW y continuar frente independiente; no recrear, migrar ni usar el nuevo servicio UNI. Sin pagos ni cambio de producción. Certification Runner primario; no cambiar gates, umbral, SHA/attempt ni criterios científicos.

**VIGENCIA-STEM-001:** cierre uniforme con ADM/UNI, IMPLEMENTADO, IMPLEMENTADO — VIGENTE, REVALIDACIÓN PENDIENTE, REABIERTO POR REGRESIÓN. Separar implementación histórica y vigencia; comparar dependencias transitivas, revalidar solo alcance pertinente, no abrir por cambio de SHA ajeno; REVIEW si evidencia insuficiente, reapertura solo regresión demostrada. No emitir PASS/REUSE o nuevos enums hasta validación de lectores; conservar recibos, continuidad y CAS. Cierre STEM independiente de cierre científico. Prioridad de mejora STEM-05 y recuperación de campañas activas.
